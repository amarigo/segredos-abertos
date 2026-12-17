"""Nota de transparência dos portais (PNTP): leitura da planilha dentro do ZIP sem baixar o ZIP inteiro, acento
consertado, cada prefeitura e câmara na cidade certa do TSE, nota não conferida marcada, e a fonte fora do ar."""
import json
from pathlib import Path

import pytest

import fakegov_pntp as F
from fakegov import FakeGov, instalar
from sa_etl import transparencia as T
from sa_etl import util
from sa_etl.validar import Resultado, _conferir_transparencia

MUNICIPIOS = [["71072", "São Paulo", "SP"], ["62910", "Campinas", "SP"], ["70670", "Santa Bárbara D'Oeste", "SP"],
              ["41238", "Belo Horizonte", "MG"], ["40000", "Cidade Anulada", "MG"], ["DF", "Brasília", "DF"]]


@pytest.fixture
def rodar(tmp_path, monkeypatch):
    gov = instalar(monkeypatch, FakeGov(anos=(2025,)))
    util.AVISOS.clear()
    util.MOTIVOS_FALHA.clear()
    saida = tmp_path / "data"
    (saida / "representantes").mkdir(parents=True)
    (saida / "representantes" / "indice.json").write_text(json.dumps({"municipios": MUNICIPIOS}), encoding="utf-8")

    def _rodar():
        T.coletar(saida, tmp_path / "cache")
        return saida / "representantes" / "t"
    _rodar.gov, _rodar.saida, _rodar.cache = gov, saida, tmp_path / "cache"
    return _rodar


def ler(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- peças pequenas

@pytest.mark.parametrize("bruto,certo", [
    ("Prefeitura Municipal de Abadia de Goi√°s", "Prefeitura Municipal de Abadia de Goiás"),
    ("Intermedi√°rio", "Intermediário"), ("C√¢mara Municipal de Parais√≥polis", "Câmara Municipal de Paraisópolis"),
    ("Já certo: Itajubá", "Já certo: Itajubá"), ("Sem acento", "Sem acento"), (None, None), (12.5, 12.5),
])
def test_conserta_o_acento_da_fonte(bruto, certo):
    assert T.texto(bruto) == certo


@pytest.mark.parametrize("nome", ["São Paulo", "Açu", "Santa Bárbara d'Oeste", "Graccho Cardoso", "Itajubá"])
def test_conserto_desfaz_exatamente_o_estrago(nome):
    assert T.texto(F.estragar(nome)) == nome


@pytest.mark.parametrize("nome,esperado", [
    ("Prefeitura Municipal de Itajubá", ("prefeitura", "ITAJUBA")),
    ("Câmara Municipal de Santa Bárbara D'Oeste", ("camara", "SANTABARBARADOESTE")),
    ("Câmara de Vereadores de Açu", ("camara", "ASSU")),
    ("Consórcio Intermunicipal de Saúde", None), ("Governo do Estado de Minas Gerais", None),
])
def test_tipo_e_cidade_pelo_nome_do_orgao(nome, esperado):
    assert T.chave_orgao(nome) == esperado


@pytest.mark.parametrize("pntp,tse", [
    ("Arês", "Arez"), ("Açu", "Assú"), ("São Tomé das Letras", "São Thomé das Letras"), ("Gracho Cardoso", "Graccho Cardoso"),
    ("Santa Izabel do Pará", "Santa Isabel do Pará"), ("Alvorada D'Oeste", "Alvorada do Oeste"),
    ("Eldorado do Carajás", "Eldorado dos Carajás"),
])
def test_grafias_diferentes_no_tse_acham_a_mesma_cidade(pntp, tse):
    por_uf = {"XX": {T.chave(tse): "1", T.chave("Outra Cidade Qualquer"): "2"}}
    assert T.achar_cidade("XX", T.chave(pntp), por_uf) == "1"


def test_na_duvida_a_cidade_fica_de_fora():
    """Dois nomes quase iguais no estado: nenhum é escolhido (cidade errada é pior que cidade sem nota)."""
    por_uf = {"XX": {T.chave("Santa Rita do Sul"): "1", T.chave("Santa Rita do Sol"): "2"}}
    assert T.achar_cidade("XX", T.chave("Santa Rita do Sal"), por_uf) is None
    assert T.achar_cidade("YY", T.chave("Santa Rita do Sul"), por_uf) is None


@pytest.mark.parametrize("bruto,certo", [
    ("https://www.itajuba.mg.gov.br/", "https://www.itajuba.mg.gov.br/"), ("Http://x.gov.br", "http://x.gov.br"),
    ("www.avai.sp.gov.br", "http://www.avai.sp.gov.br"), ("nan", ""), ("chrome-extension://efaidnb/x.pdf", ""), (None, ""),
])
def test_link_do_portal(bruto, certo):
    assert T._site(bruto) == certo


def test_le_a_planilha_com_a_biblioteca_padrao():
    rows = T.ler_xlsx(F.xlsx(F.linhas(2026)))
    assert len(rows) == len(F.linhas(2026)) and set(rows[0]) == set(F.COLS)
    sp = rows[0]
    assert sp["indice_final"] == 96.4 and sp["revisao"] is True and sp["validacao"] is True
    assert T.texto(sp["nome"]) == "Prefeitura Municipal de São Paulo"


def test_arquivo_mais_novo_de_cada_ciclo_e_a_cartilha():
    zips, cart = T.arquivos(F.midias("dados_pntp") + F.midias("cartilha"))
    assert zips == {a: f"https://cdn.atricon.org.br/2026/11/dados_pntp_{a}.zip" for a in F.ANOS}
    assert cart == {a: f"https://cdn.atricon.org.br/2026/08/Cartilha-PNTP-{a}.pdf" for a in F.ANOS}


# ---------------------------------------------------------------- coleta

def test_nota_de_cada_cidade(rodar):
    t = rodar()
    sp = ler(t / "71072.json")
    assert sp["nome"] == "São Paulo" and sp["uf"] == "SP" and [c["ano"] for c in sp["ciclos"]] == [2026, 2025]
    c = sp["ciclos"][0]
    assert c["arquivo"].endswith("/2026/11/dados_pntp_2026.zip") and c["cartilha"].endswith("Cartilha-PNTP-2026.pdf")
    assert c["atualizado"] == "2026-11-30"
    p = c["prefeitura"]
    assert (p["indice"], p["nivel"], p["fase"], p["conferida"], p["indice_autoavaliacao"]) == (96.4, "Diamante", "revisao", True, 99.1)
    cam = c["camara"]  # o tribunal não conferiu: a nota é a do próprio órgão
    assert (cam["indice"], cam["fase"], cam["conferida"]) == (88.0, "autoavaliacao", False)
    camp = ler(t / "62910.json")["ciclos"][0]["prefeitura"]
    assert (camp["indice"], camp["fase"], camp["nivel"], camp["indice_autoavaliacao"]) == (58.39, "validacao", "Intermediário", 85.9)


def test_grafia_do_pntp_diferente_do_tse(rodar):
    sbo = ler(rodar() / "70670.json")
    assert sbo["nome"] == "Santa Bárbara D'Oeste" and sbo["ciclos"][0]["prefeitura"]["indice"] == 77.0
    assert sbo["ciclos"][0]["camara"] is None  # a câmara não foi avaliada


def test_cidade_avaliada_so_em_um_ciclo_e_cidade_que_nao_existe(rodar):
    t = rodar()
    bh = ler(t / "41238.json")["ciclos"]
    assert bh[0]["camara"]["nivel"] == "Inexistente" and bh[0]["camara"]["site"] == "" and bh[1]["camara"] is None
    assert not (t / "40000.json").exists()  # nada do PNTP para ela
    res = ler(t / "resumo.json")
    assert res["ciclos"][0]["sem_cidade"] == ["Câmara Municipal de Cidade Inventada (SP)"]


def test_orgaos_do_estado_e_medias(rodar):
    mg = ler(rodar() / "uf" / "MG.json")["ciclos"][0]
    assert [o["nome"] for o in mg["orgaos"]] == ["Governo do Estado de Minas Gerais", "Assembleia Legislativa de Minas Gerais",
                                                  "Tribunal de Contas do Estado de Minas Gerais"]
    sp = ler(rodar.saida / "representantes" / "t" / "uf" / "SP.json")["ciclos"][0]
    # média das prefeituras de SP: São Paulo, Campinas e Santa Bárbara (o consórcio não conta)
    assert sp["media_uf"]["prefeitura"] == {"media": round((96.4 + 58.39 + 77.0) / 3, 2), "n": 3, "conferidas": 3}
    assert sp["media_uf"]["camara"]["conferidas"] == 1 and sp["media_brasil"]["camara"]["n"] == 4


def test_le_so_a_planilha_e_nao_o_zip_inteiro(rodar, monkeypatch):
    monkeypatch.setattr(T, "PEDACO", 64 * 1024)  # os ZIPs de teste são pequenos; os de verdade têm até 288 MB
    rodar()
    gov = rodar.gov
    total = sum(len(z) for z in gov.pntp.zips.values())
    assert gov.pntp.bytes_enviados < total / 2  # as respostas por estado (a maior parte) não foram baixadas


def test_zip_que_nao_mudou_nao_e_lido_de_novo(rodar):
    rodar()
    antes = rodar.gov.pntp.pedidos_zip
    t = rodar()
    assert rodar.gov.pntp.pedidos_zip - antes == len(F.ANOS)  # só o pedido de 1 byte que diz a versão
    assert ler(t / "71072.json")["ciclos"][0]["prefeitura"]["indice"] == 96.4
    rodar.gov.pntp.etag[2026] = '"nova"'
    antes = rodar.gov.pntp.pedidos_zip
    rodar()
    assert rodar.gov.pntp.pedidos_zip - antes > len(F.ANOS)


def test_servidor_que_ignora_o_pedaco_pedido(rodar):
    rodar.gov.pntp.ignora_range = True
    assert ler(rodar() / "71072.json")["ciclos"][0]["prefeitura"]["indice"] == 96.4


def test_fonte_fora_do_ar_usa_a_copia_e_avisa(rodar):
    rodar()
    rodar.gov.falhar("atricon.org.br", "500")
    t = rodar()
    assert ler(t / "71072.json")["ciclos"][0]["prefeitura"]["indice"] == 96.4
    assert any("PNTP" in a and "lista de arquivos" in a for a in util.AVISOS)


def test_fonte_fora_do_ar_sem_copia_nao_derruba_a_coleta(rodar):
    from sa_etl import build
    rodar.gov.falhar("atricon.org.br", "500")
    build.coletar_transparencia(rodar.saida, rodar.cache)
    assert any("PNTP" in a and "falhou" in a for a in util.AVISOS)
    assert "PNTP" in util.MOTIVOS_FALHA


def test_planilha_sem_as_colunas_fica_de_fora(rodar, monkeypatch):
    monkeypatch.setattr(F, "COLS", [c for c in F.COLS if c != "indice_final"])
    rodar.gov.pntp.zips = {a: F.zip_ciclo(a) for a in F.ANOS}
    with pytest.raises(RuntimeError, match="nenhum ciclo"):
        rodar()
    assert any("não pôde ser lido" in a for a in util.AVISOS)


# ---------------------------------------------------------------- conferência

def test_conferencia_aceita_a_coleta(rodar):
    rodar()
    r = Resultado()
    _conferir_transparencia(rodar.saida, r)
    assert r.erros == [] and any("Cidade Inventada" in a for a in r.alertas)


@pytest.mark.parametrize("estrago,erro", [
    ({"indice": 40.0}, "fora da faixa do nível Diamante"),
    ({"indice": 140.0}, "fora de 0 a 100"),
    ({"nivel": "Platina"}, "nível desconhecido"),
    ({"fase": "autoavaliacao"}, "conferida sem o tribunal"),
    ({"nome": "Prefeitura Municipal de S√£o Paulo"}, "acento estragado"),
    ({"site": "javascript:alert(1)"}, "link do portal inválido"),
])
def test_conferencia_barra_nota_errada(rodar, estrago, erro):
    t = rodar()
    d = ler(t / "71072.json")
    d["ciclos"][0]["prefeitura"].update(estrago)
    (t / "71072.json").write_text(json.dumps(d), encoding="utf-8")
    r = Resultado()
    _conferir_transparencia(rodar.saida, r)
    assert any(erro in e for e in r.erros), r.erros
