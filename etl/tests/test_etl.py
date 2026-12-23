"""Testes com dados fictícios mínimos (apenas para testar o código, nunca exibidos no site)."""
import json
import random

from sa_etl import autorias, camara, senado, ideologia, cnpj, recursos, validar
from sa_etl.build import montar
from sa_etl.categorias import grupo_de, tema_de
from sa_etl.util import cnpj_valido, read_csv_text, to_float, mask_cpf


def test_grupos():
    assert grupo_de("PASSAGEM AÉREA - SIGEPA") == "pessoal"
    assert grupo_de("COMBUSTÍVEIS E LUBRIFICANTES.") == "pessoal"
    assert grupo_de("DIVULGAÇÃO DA ATIVIDADE PARLAMENTAR.") == "servicos"
    assert grupo_de("MANUTENÇÃO DE ESCRITÓRIO DE APOIO À ATIVIDADE PARLAMENTAR") == "escritorio"


def test_temas_do_resumo():
    # Câmara e Senado com nomes diferentes caem no mesmo tema; a categoria mista do Senado fica separada
    assert tema_de("PASSAGEM AÉREA - SIGEPA") == tema_de("Passagens aéreas, aquáticas e terrestres nacionais")
    assert tema_de("COMBUSTÍVEIS E LUBRIFICANTES.") == "Combustível"
    assert "Senado" in tema_de("Locomoção, hospedagem, alimentação, combustíveis e lubrificantes")
    assert tema_de("SERVIÇO DE TÁXI, PEDÁGIO E ESTACIONAMENTO") == tema_de("LOCAÇÃO OU FRETAMENTO DE VEÍCULOS AUTOMOTORES")
    # material do escritório do Senado cita "despesas postais", mas é escritório, não correio
    assert tema_de("Aquisição de material de consumo para uso no escritório político, inclusive despesas postais") \
        == tema_de("MANUTENÇÃO DE ESCRITÓRIO DE APOIO À ATIVIDADE PARLAMENTAR")
    assert tema_de("SERVIÇOS POSTAIS") == "Correio"


def test_numeros_e_cpf():
    assert to_float("1.234,56") == 1234.56
    assert to_float("1234.56") == 1234.56
    assert mask_cpf("123.456.789-01") == "***.456.789-**"


COTA = '''"txNomeParlamentar";"cpf";"ideCadastro";"sgUF";"sgPartido";"txtDescricao";"txtFornecedor";"txtCNPJCPF";"datEmissao";"vlrLiquido";"numMes";"numAno";"nuDeputadoId";"urlDocumento"
"Fulano";"1";"1";"SP";"AAA";"PASSAGEM AÉREA - SIGEPA";"Cia Aérea";"11.111.111/0001-11";"2025-03-01T00:00:00";"1500.50";"3";"2025";"1";""
"Fulano";"1";"1";"SP";"AAA";"DIVULGAÇÃO DA ATIVIDADE PARLAMENTAR.";"Gráfica";"22222222000122";"2025-04-01T00:00:00";"3000";"4";"2025";"1";""
"Outro";"9";"9";"RJ";"BBB";"DIVULGAÇÃO DA ATIVIDADE PARLAMENTAR.";"Gráfica";"22222222000122";"2025-04-01T00:00:00";"999";"4";"2025";"9";""
'''


def test_parse_cota_filtra_e_converte():
    rows = camara.parse_cota(read_csv_text(COTA), {"dep-1"})
    assert len(rows) == 2
    assert rows[0]["grupo"] == "pessoal" and rows[0]["valor"] == 1500.5
    assert rows[1]["doc"] == "22222222000122"


def test_parse_ceaps():
    rows = senado.parse_ceaps([{"codSenador": 5, "ano": 2026, "mes": 1, "tipoDespesa": "Locomoção, hospedagem",
                                "cpfCnpj": "02.964.380/0001-00", "fornecedor": "X", "data": "2026-01-07",
                                "valorReembolsado": 10}], {"sen-5"})
    assert rows[0]["doc"] == "02964380000100" and rows[0]["grupo"] == "pessoal"


def test_votacoes_senado_ignora_secreta():
    items = [{"codigoSessaoVotacao": 1, "votacaoSecreta": "S", "votos": [{"codigoParlamentar": 5, "siglaVotoParlamentar": "Votou"}]},
             {"codigoSessaoVotacao": 2, "votacaoSecreta": "N", "dataSessao": "2026-09-01", "sigla": "PL", "numero": "1",
              "ano": 2026, "resultadoVotacao": "A",
              "votos": [{"codigoParlamentar": 5, "siglaVotoParlamentar": "Sim", "siglaPartidoParlamentar": "AAA"}]}]
    v, vs = senado.parse_votacoes(items, {"sen-5"})
    assert [x["id"] for x in v] == ["sf-2"] and vs[0]["voto"] == "Sim"


def test_posicoes_separa_dois_blocos():
    random.seed(1)
    votos, partido = [], {}
    for i in range(40):
        p = f"dep-{i}"
        partido[p] = "PL" if i < 20 else "PT"
        for j in range(30):
            lado = (i < 20) == (j % 2 == 0)
            if random.random() < 0.05:
                lado = not lado
            votos.append({"politico": p, "votacao": f"v{j}", "voto": "Sim" if lado else "Não"})
    pos = ideologia.posicoes(votos, partido)
    assert sum(pos[f"dep-{i}"] for i in range(20)) > 0 > sum(pos[f"dep-{i}"] for i in range(20, 40))


def test_socios_em_comum():
    emps = {"1": {"socios": [{"nome": "Maria Silva", "doc": "***123456**"}]},
            "2": {"socios": [{"nome": "MARIA SILVA", "doc": "***123456**"}]},
            "3": {"socios": [{"nome": "Maria Silva", "doc": "***999999**"}]}}
    assert cnpj.socios_em_comum(emps) == {"MARIA SILVA|***123456**": ["1", "2"]}


def test_montar_gera_arquivos(tmp_path):
    pols = [{"id": "dep-1", "casa": "camara", "cargo": "Deputado(a) Federal", "nome": "Fulano", "partido": "AAA",
             "uf": "SP", "foto": "", "fonte": ""}]
    desp = camara.parse_cota(read_csv_text(COTA), {"dep-1"})
    votac = [{"id": "cd-1", "casa": "camara", "data": "2025-05-01", "descricao": "Teste", "aprovada": True,
              "proposicao": None, "orientacoes": {"Governo": "Sim"}, "fonte": ""}]
    votos = [{"votacao": "cd-1", "politico": "dep-1", "voto": "Sim", "partido": "AAA"}]
    emps = {"22222222000122": {"cnpj": "22222222000122", "razao_social": "GRAFICA LTDA", "situacao": "ATIVA",
                               "abertura": "2025-03-01", "capital_social": 1000, "socios": [
                                   {"nome": "Maria", "doc": "***1**", "qualificacao": "Sócio", "entrada": ""}]}}
    montar({"politicos": pols, "despesas": desp, "votacoes": votac, "votos": votos, "empresas": emps}, tmp_path, [2025])
    p = json.loads((tmp_path / "p" / "dep-1.json").read_text())
    assert p["total"] == 4500.5 and p["anos"]["2025"]["grupos"]["servicos"] == 3000 and p["por_ano"]["2025"]["custo_total"] == 4500.5
    e = json.loads((tmp_path / "e" / "22222222000122.json").read_text())
    assert e["socios"][0]["nome"] == "Maria"
    assert any("dias antes" in a for a in e["alertas"])
    assert json.loads((tmp_path / "votacoes.json").read_text())[0]["sim"] == 1


def test_lista_completa_de_notas_com_categoria(tmp_path):
    """Todas as notas do ano ficam num arquivo à parte, cada uma com o tipo de despesa oficial e o tema simples;
    a soma bate com o total, o CPF sai mascarado e a conferência aceita o arquivo."""
    pols = [{"id": "dep-1", "casa": "camara", "cargo": "Deputado(a) Federal", "nome": "Fulano", "partido": "AAA",
             "uf": "SP", "foto": "", "fonte": ""}]
    base = {"politico": "dep-1", "ano": 2025, "grupo": "pessoal", "url": "", "link": ""}
    desp = [{**base, "mes": 3, "data": "2025-03-02", "categoria": "Locação ou fretamento de veículos automotores",
             "fornecedor": "Locadora", "doc": "22222222000122", "valor": 3000.0},
            {**base, "mes": 5, "data": "2025-05-10", "categoria": "Aluguel de imóveis para escritório político",
             "grupo": "escritorio", "fornecedor": "José", "doc": "12345678909", "valor": 1500.5},
            {**base, "mes": 1, "data": "2025-01-20", "categoria": "Combustíveis e lubrificantes.",
             "fornecedor": "Posto", "doc": "33333333000133", "valor": 99.9}]
    montar({"politicos": pols, "despesas": desp, "votacoes": [], "votos": [], "empresas": {}}, tmp_path, [2025])
    p = json.loads((tmp_path / "p" / "dep-1.json").read_text())
    assert p["anos"]["2025"]["n_notas"] == 3
    x = json.loads((tmp_path / "p" / "notas" / "dep-1-2025.json").read_text())
    linhas = [dict(zip(x["colunas"], n)) for n in x["notas"]]
    assert [n["data"] for n in linhas] == ["2025-05-10", "2025-03-02", "2025-01-20"]  # mais recente primeiro
    assert linhas[0]["doc"] == "***.456.789-**"
    assert x["temas"]["Locação ou fretamento de veículos automotores"] == "Carro alugado, táxi, pedágio e estacionamento"
    assert x["temas"]["Aluguel de imóveis para escritório político"] == "Escritório: aluguel, contas e material"
    assert round(sum(n["valor"] for n in linhas), 2) == p["total"]
    r = validar.Resultado()
    validar._conferir_politico(tmp_path, p, r)
    assert not r.erros
    # uma nota a menos no arquivo: a conferência barra
    x["notas"].pop()
    (tmp_path / "p" / "notas" / "dep-1-2025.json").write_text(json.dumps(x))
    r = validar.Resultado()
    validar._conferir_politico(tmp_path, p, r)
    assert any("lista completa" in e for e in r.erros)


def test_lista_completa_so_nos_anos_pedidos(tmp_path):
    pols = [{"id": "dep-1", "casa": "camara", "cargo": "", "nome": "F", "partido": "A", "uf": "SP", "foto": "", "fonte": ""}]
    desp = [{"politico": "dep-1", "ano": a, "mes": 1, "data": f"{a}-01-02", "categoria": "Telefonia", "grupo": "escritorio",
             "fornecedor": "Tel", "doc": "", "valor": 10.0, "url": ""} for a in (2024, 2025)]
    montar({"politicos": pols, "despesas": desp, "votacoes": [], "votos": [], "empresas": {}}, tmp_path, [2024, 2025], [2025])
    assert (tmp_path / "p" / "notas" / "dep-1-2025.json").exists()
    assert not (tmp_path / "p" / "notas" / "dep-1-2024.json").exists()
    p = json.loads((tmp_path / "p" / "dep-1.json").read_text())
    assert "n_notas" not in p["anos"]["2024"] and p["anos"]["2025"]["n_notas"] == 1


def test_senado_usa_voto_do_lider_como_orientacao():
    items = [{"codigoSessaoVotacao": 3, "votacaoSecreta": "N", "votos": [
        {"codigoParlamentar": 5, "siglaVotoParlamentar": "Não", "nomeParlamentar": senado.LIDER_GOVERNO_SENADO}]}]
    v, _ = senado.parse_votacoes(items, {"sen-5"})
    assert v[0]["orientacoes"] == {"Governo (voto do líder)": "Não"}


def test_auxilio_moradia_entra_positivo():
    """O arquivo anual traz a complementação do auxílio-moradia com valor líquido negativo; a página oficial soma positivo."""
    csv_ = ('"ideCadastro";"nuDeputadoId";"txtDescricao";"vlrDocumento";"vlrLiquido";"numAno";"numMes"\n'
            '"1";"3001";"COMPLEMENTAÇÃO DO AUXÍLIO-MORADIA";"2841.54";"-2841.54";"2025";"1"\n'
            '"1";"3001";"PASSAGEM AÉREA - SIGEPA";"-500";"-500";"2025";"1"\n')
    rows = camara.parse_cota(read_csv_text(csv_), {"dep-1"})
    assert [r["valor"] for r in rows] == [2841.54, -500]  # devolução de passagem continua negativa


def test_valor_da_nota_aceita_o_sinal_antigo_e_o_novo():
    """Em 22/12/2026 a Câmara trocou o sinal do vlrLiquido em todos os anos (oficial.MOTIVOS["camara_sinal_liquido"]).
    Linhas reais dos arquivos de hoje e do formato antigo dão o mesmo valor."""
    cab = '"ideCadastro";"nuDeputadoId";"txtDescricao";"vlrDocumento";"vlrGlosa";"vlrLiquido";"numAno";"numMes"\n'
    linhas = [
        ("COMBUSTÍVEIS E LUBRIFICANTES", "374.0", "0.0", "-374.0", 374.0),  # novo: dep. 204492, 01/2025
        ("COMBUSTÍVEIS E LUBRIFICANTES", "374.0", "0.0", "374.0", 374.0),  # antigo
        ("MANUTENÇÃO DE ESCRITÓRIO DE APOIO", "800.0", "85.71", "-714.29", 714.29),  # com glosa
        ("HOSPEDAGEM ,EXCETO DO PARLAMENTAR NO DISTRITO FEDERAL", "295.5", "0.0", "-283.5", 283.5),  # cota do mês no fim
        ("SERVIÇO DE TÁXI, PEDÁGIO E ESTACIONAMENTO", "77.0", "0.0", "0.0", None),  # nada pago: fica de fora
        ("PASSAGEM AÉREA - SIGEPA", "1200.0", "0.0", "1200.0", 1200.0),  # passagem: positiva nos dois
        ("PASSAGEM AÉREA - SIGEPA", "-500.0", "0.0", "-500.0", -500.0),  # devolução continua negativa
        ("COMPLEMENTAÇÃO DO AUXÍLIO-MORADIA", "2841.54", "0.0", "2841.54", 2841.54),  # novo
        ("COMPLEMENTAÇÃO DO AUXÍLIO-MORADIA", "2841.54", "0.0", "-2841.54", 2841.54),  # antigo
        # Anos antigos (arquivos de 23/12/2026): documento negativo que não é devolução. Telefone do imóvel funcional
        # (2008, nota 3952163) e Correios (2009 a 2023) entram na cota, como nas somas publicadas antes da troca.
        ("TELEFONIA", "-80.01", "0.0", "-80.01", 80.01),
        ("TELEFONIA", "-80.01", "0.0", "80.01", 80.01),  # antigo
        ("SERVIÇOS POSTAIS", "-35.5", "0.0", "-35.5", 35.5),
        ("PASSAGEM AÉREA - RPA", "-420.0", "0.0", "-420.0", -420.0),  # RPA: documento negativo é devolução mesmo
    ]
    csv_ = cab + "".join(f'"1";"3001";"{c}";"{d}";"{g}";"{l}";"2025";"1"\n' for c, d, g, l, _ in linhas)
    rows = camara.parse_cota(read_csv_text(csv_), {"dep-1"})
    assert [r["valor"] for r in rows] == [v for *_, v in linhas if v is not None]


def test_cota_guardada_com_versao_apaga_a_antiga(tmp_path):
    """Os anos fechados ficam guardados para sempre: quando o formato muda, a cópia antiga tem de sair."""
    velho = tmp_path / "camara-cota-2023.csv.zip"
    velho.write_bytes(b"x")
    novo = camara.arquivo_cota(tmp_path, 2023)
    assert not velho.exists() and novo.name == f"camara-cota-2023-v{camara.VERSAO_COTA}.csv.zip"


def test_cota_usa_idecadastro():
    csv_ = '"ideCadastro";"nuDeputadoId";"txtDescricao";"vlrLiquido";"numAno";"numMes"\n"204379";"3001";"TELEFONIA";"10";"2025";"1"\n'
    rows = camara.parse_cota(read_csv_text(csv_), {"dep-204379"})
    assert rows and rows[0]["politico"] == "dep-204379"


def test_cnpj_valido():
    assert cnpj_valido("33.683.111/0001-07")
    assert not cnpj_valido("00000000000001")
    assert not cnpj_valido("33683111000108")


RESUMO_CAMARA = """<main><h3>Cota parlamentar <a>?</a></h3><table><tr><td>Gasto</td><td>463.434,64</td><td>87%</td></tr>
<tr><td>Não utilizado</td><td>10,00</td><td>13%</td></tr></table><p>Gasto mensal</p><table><tr><td>JAN</td><td>1.000,00</td></tr></table>
<h3>Verba de gabinete <a>?</a></h3><table><tr><td>Gasto</td><td>1.275.362,63</td><td>80.19%</td></tr>
<tr><td>Não utilizado</td><td>314.992,00</td><td>19.81%</td></tr></table><p>Gasto mensal</p>
<table><tr><td>JAN</td><td>90.210,79</td><td>71.89%</td></tr><tr><td>FEV</td><td>99.718,07</td><td>74.88%</td></tr></table>
<h3>Pessoal de gabinete <a>?</a></h3> <a> 18 pessoas </a>
<h3>Salário mensal bruto <a>? </a></h3> <a>R$ 46.366,19</a>
<h3>Imóvel funcional <a>?</a></h3> <span> Faz uso desde 09/03/2023 </span>
<h3>Auxílio-moradia <a>?</a></h3> <span> Não recebe o auxílio </span>
<h3>Viagens em missão oficial <a>?</a></h3> <a>1</a>
<h3>Passaporte diplomático <a>?</a></h3> <a> Possui </a></main>"""


def test_resumo_camara():
    r = recursos.parse_camara_resumo(RESUMO_CAMARA)
    assert r["cota_oficial"] == 463434.64
    assert r["verba_gasto"] == 1275362.63 and r["verba_disponivel"] == 1590354.63
    assert r["verba_meses"] == [{"mes": 1, "valor": 90210.79}, {"mes": 2, "valor": 99718.07}]
    assert r["n_pessoal"] == 18 and r["salario_bruto"] == 46366.19
    assert r["imovel_funcional"] == "Faz uso desde 09/03/2023"
    assert r["auxilio_moradia"] == "Não recebe o auxílio"
    assert r["viagens_missao"] == 1 and r["passaporte_diplomatico"] == "Possui"


def test_pessoal_e_salario_camara():
    h = """<table><thead><tr><th>Nome</th></tr></thead><tbody><tr><td>ALINE MARIA</td><td>SECRETÁRIO PARLAMENTAR</td>
    <td>SP15</td><td>De 19/02/2025 a 17/02/2026</td><td><a>Consultar</a></td></tr></tbody></table>"""
    assert recursos.parse_camara_pessoal(h) == [{"nome": "ALINE MARIA", "grupo": "Secretário parlamentar", "cargo": "SP15",
                                                 "periodo": "De 19/02/2025 a 17/02/2026"}]
    s = "<table><tbody><tr><td>01</td><td><a> 44.008,52 </a></td></tr><tr><td>02</td><td><a> 46.366,191 </a></td></tr></tbody></table>"
    assert recursos.parse_camara_remuneracao(s) == [{"mes": 1, "valor": 44008.52}, {"mes": 2, "valor": 46366.19}]


def test_senado_recursos():
    d = {"data": [{"cotas": {"totalValor": 488073.13}, "gastosNaoInclusos": {"despesas": [
        {"recurso": "Correios", "valor": 41254.35}, {"recurso": "X", "valor": 0}], "totalValor": 41254.35},
        "beneficios": [{"beneficio": "Auxílio-Moradia", "utilizacao": "Utilizou"}],
        "pessoal": [{"local": "Gabinete", "quantidade": 41, "vinculos": [{"vinculo": "Comissionado", "quantidade": 38}]}]}]}
    r = recursos.parse_senado_json(d)
    assert r["cota_oficial"] == 488073.13 and r["outros_total"] == 41254.35 and len(r["outros_gastos"]) == 1
    assert r["n_pessoal"] == 41 and r["beneficios"][0]["utilizacao"] == "Utilizou"
    h = """<table> <caption>Funcionários Comissionados</caption> <thead><tr><th>F</th></tr></thead> <tbody>
    <tr><td><a><span>ELIA SANTOS</span></a></td><td>SF02</td><td>ASSESSOR PARLAMENTAR</td></tr></tbody></table>"""
    assert recursos.parse_senado_pessoal(h) == [{"nome": "ELIA SANTOS", "grupo": "Comissionados", "cargo": "Assessor parlamentar (SF02)", "periodo": ""}]


def test_mesmo_endereco():
    end = {"cep": "30.140-010", "numero": "100", "complemento": "Sala 2"}
    emps = {"11111111000111": {"endereco": end}, "11111111000222": {"endereco": end},  # filial: mesma empresa
            "22222222000122": {"endereco": dict(end, complemento="SALA 2")},
            "33333333000133": {"endereco": dict(end, numero="S/N")}}
    g = cnpj.mesmo_endereco(emps)
    assert list(g.values()) == [["11111111000111", "11111111000222", "22222222000122"]]
    assert cnpj.mesmo_endereco({"11111111000111": {"endereco": end}, "11111111000222": {"endereco": end}}) == {}


def test_montar_marca_mesmo_endereco(tmp_path):
    pols = [{"id": "dep-1", "casa": "camara", "cargo": "Deputado(a) Federal", "nome": "Fulano", "partido": "AAA",
             "uf": "SP", "foto": "", "fonte": ""}]
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 1, "data": "2025-01-02", "categoria": "x", "grupo": "servicos",
             "fornecedor": f"E{c}", "doc": c, "valor": 5000.0, "url": ""} for c in ("11111111000111", "22222222000122")]
    end = {"cep": "30140010", "numero": "100", "complemento": ""}
    emps = {c: {"cnpj": c, "razao_social": f"E{c}", "situacao": "ATIVA", "abertura": "", "capital_social": 0,
                "endereco": end, "socios": [{"nome": "Ana", "doc": "***1**", "qualificacao": "", "entrada": ""}]}
            for c in ("11111111000111", "22222222000122")}
    montar({"politicos": pols, "despesas": desp, "votacoes": [], "votos": [], "empresas": emps,
            "recursos": {"dep-1": {2025: {"salario_ano": 100.0, "verba_gasto": 50.0}}}}, tmp_path, [2025])
    e = json.loads((tmp_path / "e" / "11111111000111.json").read_text())
    assert e["mesmo_endereco"] == [{"cnpj": "22222222000122", "nome": "E22222222000122", "total": 5000.0, "mesmos_socios": True}]
    assert any("mesmo endereço" in a for a in e["alertas"])
    assert e["n_notas"] == 1 and e["notas_por_ano"] == {"2025": 1}
    notas = json.loads((tmp_path / "e" / "notas" / "11111111000111-2025.json").read_text())
    assert notas == [["2025-01-02", "dep-1", "x", 5000.0, "", "", ""]]
    assert e["por_mes"] == [{"politico": "dep-1", "nome": "Fulano", "ano": 2025, "mes": 1, "valor": 5000.0}]
    p = json.loads((tmp_path / "politicos.json").read_text())[0]
    assert p["por_ano"]["2025"]["custo_total"] == 10150.0
    part = json.loads((tmp_path / "partidos.json").read_text())[0]
    assert part["por_ano"]["2025"]["cota_por_membro"] == 10000.0


def test_completa_com_valor_oficial():
    from sa_etl.build import completar_com_oficial, SEM_NOTA
    pols = [{"id": "dep-1", "casa": "camara"}]
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 8, "valor": 100.0}]
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 8, "valor": 150.0}, {"mes": 9, "valor": 20.0}]}}}
    out = completar_com_oficial(desp, pols, rec)
    extra = [d for d in out if d.get("sem_nota")]
    assert [(d["mes"], d["valor"], d["categoria"]) for d in extra] == [(8, 50.0, SEM_NOTA), (9, 20.0, SEM_NOTA)]
    assert recursos.parse_camara_resumo(RESUMO_CAMARA)["cota_meses"] == [{"mes": 1, "valor": 1000.0}]


def test_temas():
    from sa_etl.temas import temas_de
    assert temas_de("Amplia o limite de faturamento do MEI") == ["Micro e pequenas empresas"]
    assert temas_de("Dispõe sobre o meio ambiente") == ["Meio ambiente"]
    assert "Mulheres" in temas_de("Altera a Lei Maria da Penha")
    assert temas_de("Denomina viaduto") == []


def test_salario_de_senador_usa_subsidio():
    from sa_etl.build import salario_senadores
    pols = [{"id": "dep-1", "casa": "camara"}, {"id": "dep-2", "casa": "camara"}, {"id": "sen-1", "casa": "senado"}]
    rec = {"dep-1": {2025: {"salario_meses": [{"mes": 1, "valor": 100.0}]}},
           "dep-2": {2025: {"salario_meses": [{"mes": 1, "valor": 100.0}]}}, "sen-1": {2025: {"cota_oficial": 5}}}
    out = salario_senadores(pols, rec)
    assert out["sen-1"][2025]["salario_ano"] == 100.0 and out["sen-1"][2025]["cota_oficial"] == 5


def test_fora_do_periodo_oficial():
    from sa_etl.build import fora_do_periodo_oficial
    ds = [{"mes": 1, "valor": 100.0}, {"mes": 2, "valor": 50.0}, {"mes": 7, "valor": -30.0}]
    r = {"cota_meses": [{"mes": 2, "valor": 50.0}]}
    assert fora_do_periodo_oficial(ds, r) == {"fora_do_periodo": 70.0, "meses_fora": [1, 7]}
    assert fora_do_periodo_oficial(ds, {}) == {}


def test_donos_finais_segue_holdings():
    todas = {
        "11111111000111": {"razao_social": "GRAFICA", "socios": [
            {"nome": "HOLDING X LTDA", "doc": "22222222000122", "qualificacao": "Sócio"},
            {"nome": "ANA", "doc": "***111111**", "qualificacao": "Sócio"}]},
        "22222222000122": {"razao_social": "HOLDING X LTDA", "socios": [
            {"nome": "HOLDING Y SA", "doc": "33333333000133", "qualificacao": "Sócio"},
            {"nome": "BETO", "doc": "***222222**", "qualificacao": "Sócio-Administrador"},
            {"nome": "FOREIGN CORP", "doc": "", "qualificacao": "Sócio Pessoa Jurídica Domiciliado no Exterior", "tipo": "estrangeiro"}]},
        "33333333000133": {"razao_social": "HOLDING Y SA", "socios": [
            {"nome": "HOLDING X LTDA", "doc": "22222222000122", "qualificacao": "Sócio"}]},  # ciclo
        "44444444000144": {"razao_social": "OUTRA", "socios": [{"nome": "BETO", "doc": "***222222**"}]},
    }
    d = cnpj.donos_finais("11111111000111", todas)
    por_nome = {x["nome"]: x for x in d}
    assert por_nome["ANA"]["cadeia"] == [] and por_nome["ANA"]["fim"] == "pessoa"
    assert [c["nome"] for c in por_nome["BETO"]["cadeia"]] == ["HOLDING X LTDA"]
    assert por_nome["FOREIGN CORP"]["fim"] == "estrangeiro"
    assert any(x["fim"] == "ciclo" for x in d)
    # a outra empresa do Beto aparece ligada à gráfica, através da holding
    comuns = cnpj.socios_em_comum({k: todas[k] for k in ("11111111000111", "44444444000144")},
                                  {k: todas[k] for k in ("22222222000122", "33333333000133")})
    assert ["11111111000111", "44444444000144"] in comuns.values()


def test_buscar_socias_busca_por_niveis(tmp_path, monkeypatch):
    base = {"22222222000122": {"razao_social": "H1", "socios": [{"nome": "H2", "doc": "33333333000133"}]},
            "33333333000133": {"razao_social": "H2", "socios": [{"nome": "ZE", "doc": "***1**"}]}}
    monkeypatch.setattr(cnpj, "_fetch", lambda c, cache: base.get(c))
    emps = {"1": {"socios": [{"nome": "H1", "doc": "22222222000122"}]}}
    assert set(cnpj.buscar_socias(emps, tmp_path)) == {"22222222000122", "33333333000133"}


def test_ampliar_cresce_a_cada_coleta_sem_repetir_consultas(tmp_path, monkeypatch):
    """Além das maiores, cada coleta busca só `limite` empresas novas; as já guardadas vêm do cache."""
    import os
    import time
    consultas = []

    def fetch(c, cache, dias=cnpj.DIAS_CACHE):
        f = cache / f"{c}.json"
        if f.exists() and time.time() - f.stat().st_mtime < dias * 86400:
            return json.loads(f.read_text())
        consultas.append(c)
        f.write_text(json.dumps({"razao_social": c, "socios": []}))
        return {"razao_social": c, "socios": []}
    monkeypatch.setattr(cnpj, "_fetch", fetch)
    todas = [f"{i:014d}" for i in range(1, 8)]
    assert set(cnpj.ampliar(todas, tmp_path, limite=3)) == set(todas[:3])
    assert sorted(consultas) == todas[:3]
    consultas.clear()
    assert set(cnpj.ampliar(todas, tmp_path, limite=3)) == set(todas[:6]), "as 3 de antes continuam, sem nova consulta"
    assert sorted(consultas) == todas[3:6]
    # Cópia vencida: volta para a fila depois das que faltam, e a antiga fica enquanto isso
    velho = time.time() - (cnpj.DIAS_CACHE + 5) * 86400
    os.utime(tmp_path / f"{todas[0]}.json", (velho, velho))
    consultas.clear()
    assert set(cnpj.ampliar(todas, tmp_path, limite=1)) == set(todas)
    assert consultas == [todas[6]]
    consultas.clear()
    cnpj.ampliar(todas, tmp_path, limite=1)
    assert consultas == [todas[0]]


def test_socio_empresa_so_com_raiz_do_cnpj():
    s = {"nome": "AEROTUR HOLDING LTDA", "doc": "07575651", "qualificacao": "Sócio"}
    assert cnpj.tipo_socio(s) == "empresa"
    assert cnpj.cnpj_socio(s) == "07575651000159"  # matriz, com dígitos verificadores
    todas = {"11111111000111": {"razao_social": "A", "socios": [s]},
             "07575651000159": {"razao_social": "AEROTUR HOLDING LTDA", "socios": [{"nome": "ZE", "doc": "***123456**"}]}}
    d = cnpj.donos_finais("11111111000111", todas)
    assert d[0]["nome"] == "ZE" and d[0]["cadeia"][0]["cnpj"] == "07575651000159"


LISTA_HTML = """<table><thead><tr><th>Fornecedor</th></tr></thead><tbody>
<tr><td>LATAM Airlines Brasil</td><td>02.012.862/0001-60</td><td>15/10/2025</td><td>9572255027892</td>
<td>R$3.019,06</td><td></td><td>R$3.019,06</td>
<td><a href="/cota-parlamentar/documento?nuDeputadoId=2227&amp;
		numMes=10&amp;numAno=2025&amp;despesa=998&amp;cnpjFornecedor=02012862000160&amp;idDocumento=9572255027892&amp;idDocumentoFiscal=D4A9">detalhe</a></td></tr>
<tr><td>Gol Linhas Aéreas</td><td>07.575.651/0001-59</td><td>11/11/2025</td><td>1272148920939</td>
<td>(R$2.186,27)</td><td></td><td>(R$2.186,27)</td><td><a href="/cota-parlamentar/documento?nuDeputadoId=2227&amp;numMes=11">detalhe</a></td></tr>
<tr><td>Total</td><td>R$5.047,83</td></tr></tbody></table>"""


def test_lista_oficial_de_passagens():
    from sa_etl import passagens
    r = passagens.parse_lista(LISTA_HTML)
    assert len(r) == 2
    assert r[0]["fornecedor"] == "LATAM Airlines Brasil" and r[0]["doc"] == "02012862000160"
    assert r[0]["data"] == "2025-10-15" and r[0]["numero"] == "9572255027892" and r[0]["valor"] == 3019.06
    assert r[0]["url"].startswith("https://www.camara.leg.br/cota-parlamentar/documento?nuDeputadoId=2227&numMes=10")
    assert "\t" not in r[0]["url"] and " " not in r[0]["url"]
    assert r[1]["valor"] == -2186.27  # devolução


def test_busca_passagens_sem_repetir_e_completa_o_resto(tmp_path, monkeypatch):
    from sa_etl import build, passagens
    monkeypatch.setattr(passagens, "_get_text", lambda url, **kw: LISTA_HTML)
    pols = [{"id": "dep-1", "casa": "camara"}]
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 10, "valor": 3019.06, "nu": "2227", "num": "9572255027892"}]
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 10, "valor": 3019.06 + 500}]}}}
    novas = build.buscar_passagens(desp, pols, rec, tmp_path)
    assert [(n["num"], n["valor"], n["link"]) for n in novas] == [("1272148920939", -2186.27, "detalhe")]  # a LATAM já estava
    resto = build.completar_com_oficial(desp + novas, pols, rec)[-1]
    assert resto["sem_nota"] and resto["valor"] == 2686.27 and "sumarizado?nuDeputadoId=2227" in resto["url"]


def test_mes_com_mais_passagens_devolvidas_fica_igual_ao_oficial(tmp_path, monkeypatch):
    """A verificação achou: a página do deputado soma MENOS que as notas quando há mais devoluções de passagens
    (SIGEPA) que compras no mês. Os dados abertos não trazem nenhuma das duas; a lista oficial traz."""
    from sa_etl import build, passagens
    monkeypatch.setattr(passagens, "_get_text", lambda url, **kw: LISTA_HTML)
    pols = [{"id": "dep-1", "casa": "camara"}]
    # a compra da LATAM já está nos dados abertos; a devolução da Gol não
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 11, "valor": 15000.0, "nu": "2227", "num": "1"},
            {"politico": "dep-1", "ano": 2025, "mes": 10, "valor": 3019.06, "nu": "2227", "num": "9572255027892"}]
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 11, "valor": 15000.0 - 2186.27}, {"mes": 10, "valor": 3019.06}]}}}
    novas = build.buscar_passagens(desp, pols, rec, tmp_path / "a")
    assert [(n["mes"], n["valor"]) for n in novas] == [(11, -2186.27)]
    assert build.meses_faltando(desp + novas, pols, rec) == {}
    # se a lista desceria abaixo do oficial, não é usada (a diferença fica para a verificação)
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 11, "valor": 15000.0 - 100}]}}}
    assert build.buscar_passagens(desp[:1], pols, rec, tmp_path / "b") == []


def test_links_oficiais_das_notas():
    from sa_etl.camara import link_detalhe
    from sa_etl.senado import link_lista
    u = link_detalhe("2227", 2025, 1, "10", "66.970.229/0018-05", "0013648685", "7867324")
    assert u == ("https://www.camara.leg.br/cota-parlamentar/documento?nuDeputadoId=2227&numMes=1&numAno=2025"
                 "&despesa=10&cnpjFornecedor=66970229001805&idDocumento=0013648685&idDocumentoFiscal=7867324")
    assert "/sen/6008/ceaps/8/?ano=2025" in link_lista(6008, "Passagens aéreas, aquáticas e terrestres nacionais", 2025)


def test_passagens_nunca_passam_do_total_oficial(tmp_path, monkeypatch):
    from sa_etl import build, passagens
    monkeypatch.setattr(passagens, "_get_text", lambda url, **kw: LISTA_HTML)
    pols = [{"id": "dep-1", "casa": "camara"}]
    # O bilhete da LATAM já está nos dados abertos, mas em outro mês e com zeros à esquerda: não entra de novo.
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 9, "valor": 3019.06, "nu": "2227", "num": "0009572255027892"}]
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 9, "valor": 3019.06}, {"mes": 10, "valor": 50}]}}}
    novas = build.buscar_passagens(desp, pols, rec, tmp_path / "a")
    assert [n["num"] for n in novas] == ["1272148920939"]
    # Sem nada nos dados abertos e com pouca diferença, a lista passaria do total oficial: não é usada.
    rec = {"dep-1": {2025: {"cota_meses": [{"mes": 10, "valor": 50}]}}}
    desp = [{"politico": "dep-1", "ano": 2025, "mes": 9, "valor": 10, "nu": "2227", "num": "1"}]
    assert build.buscar_passagens(desp, pols, rec, tmp_path / "b") == []


def test_notas_sem_pdf_vao_para_a_pagina_de_detalhe(tmp_path, monkeypatch):
    from sa_etl import links_notas

    publ = "https://www.camara.leg.br/cota-parlamentar/documentos/publ/"
    no_ar = {"1649/2026/1": 200, "1649/2026/2": 404}
    chamadas = []

    class Resposta:
        def __init__(self, st):
            self.status_code = st

    def head(self, url, **kw):
        k = links_notas.chave(url)
        chamadas.append(k)
        return Resposta(no_ar[k])

    monkeypatch.setattr(links_notas.requests.Session, "head", head)

    def despesas():
        base = {"politico": "dep-1", "ano": 2026, "mes": 10, "data": "2026-10-08", "doc": "02558157000162",
                "nu": "1649", "num": "6529325", "sub": "1", "link": "nota"}
        return [{**base, "url": publ + "1649/2026/1.pdf"}, {**base, "url": publ + "1649/2026/2.pdf"},
                {**base, "url": "https://www.camara.leg.br/cota-parlamentar/nota-fiscal-eletronica?ideDocumentoFiscal=3"},
                {**base, "url": "https://www25.senado.leg.br/x", "link": "lista"}]

    ds = despesas()
    r = links_notas.conferir(ds, tmp_path)
    assert sorted(chamadas) == ["1649/2026/1", "1649/2026/2"]  # só os PDFs da Câmara
    assert r["abrem"] == 1 and r["sem_pdf"] == 1 and r["despesas_trocadas"] == 1
    assert ds[0]["link"] == "nota" and ds[0]["url"].endswith("1.pdf")
    assert ds[1]["link"] == "sem_pdf"
    assert ds[1]["url"] == camara.link_detalhe("1649", 2026, 10, "1", "02558157000162", "6529325", "2")
    assert ds[2]["link"] == "nota" and ds[3]["link"] == "lista"

    # Sem tempo para conferir de novo, o que já se sabe continua valendo
    chamadas.clear()
    ds = despesas()
    links_notas.conferir(ds, tmp_path, minutos=0)
    assert chamadas == [] and ds[0]["link"] == "nota" and ds[1]["link"] == "sem_pdf"

    # Na coleta seguinte, só a que deu 404 é conferida de novo; se o PDF apareceu, volta a ser "Abrir nota"
    no_ar["1649/2026/2"] = 200
    ds = despesas()
    r = links_notas.conferir(ds, tmp_path)
    assert chamadas == ["1649/2026/2"]
    assert r["sem_pdf"] == 0 and ds[1]["link"] == "nota" and ds[1]["url"].endswith("2.pdf")


def test_lista_de_passagens_lenta_nao_trava_a_coleta(tmp_path, monkeypatch):
    from sa_etl import passagens
    chamadas = []
    monkeypatch.setattr(passagens, "_get_text", lambda url, **kw: chamadas.append(url))  # nunca responde
    meses = [("dep-1", "2227", 2024, 5)]
    assert passagens.coletar(meses, [], {("dep-1", 2024, 5): 100}, tmp_path) == []
    assert len(chamadas) == 1
    # Mês antigo que não respondeu: só tenta de novo daqui a uma semana
    passagens.coletar(meses, [], {("dep-1", 2024, 5): 100}, tmp_path)
    assert len(chamadas) == 1
    # Sem tempo: não consulta e usa o cache
    passagens.coletar([("dep-1", "2227", 2024, 6)], [], {}, tmp_path, minutos=0)
    assert len(chamadas) == 1

ATUACAO = ("Atividades na Câmara Selecione um ano abaixo 2023 2024 2025 Atuação no Plenário e Comissões 2025 Propostas legislativas de sua autoria 8 "
           "relatadas 0 Votações nominais ? em Plenário 399 Discursos em Plenário 2 Vídeo Áudio Presença Presenças Ausências justificadas "
           "Ausências não justificadas Presença em Plenário Sobre Presença em Plenário ? Presenças na Câmara 108 dias Ausências justificadas "
           "13 dias Ausências não justificadas 0 dias Presença em Comissões Sobre Presença em comissões ? Presenças na Câmara 8 reuniões "
           "Ausências justificadas 19 reuniões Ausências não justificadas 1 reunião Foi integrante das seguintes comissões: Titular")


def test_atuacao_camara():
    a = recursos.parse_camara_atuacao(ATUACAO, 2025)
    assert a == {"autoria": 8, "relatadas": 0, "votacoes": 399, "discursos": 2, "plenario": [108, 13, 0], "comissoes": [8, 19, 1]}
    assert recursos.parse_camara_atuacao(ATUACAO, 2024) is None  # a página mostrou outro ano: não serve


def test_atuacao_senado():
    d = {"DiscursosParlamentar": {"Parlamentar": {"Pronunciamentos": {"Pronunciamento": [
        {"SiglaCasaPronunciamento": "SF"}, {"SiglaCasaPronunciamento": "CN"}, {"SiglaCasaPronunciamento": "SF"}]}}}}
    assert recursos.parse_senado_discursos(json.dumps(d)) == 2
    assert senado.normaliza_voto_senado("AP") == "Em atividade parlamentar" and senado.normaliza_voto_senado("NCom") == "Ausente"
    from sa_etl.build import presenca_por_votos
    vts = {"a": {"data": "2025-03-01"}, "b": {"data": "2025-04-01"}, "c": {"data": "2025-05-01"}, "d": {"data": "2026-01-01"}}
    votos = [{"votacao": "a", "voto": "Sim"}, {"votacao": "b", "voto": "Em missão"}, {"votacao": "c", "voto": "Ausente"},
             {"votacao": "d", "voto": "Presidente (art. 51 risf)"}]
    assert dict(presenca_por_votos(votos, vts)) == {2025: [1, 1, 1], 2026: [1, 0, 0]}


def test_montar_leva_atuacao_para_o_resumo(tmp_path):
    pols = [{"id": "dep-1", "casa": "camara", "cargo": "Deputado(a) Federal", "nome": "Fulano", "partido": "AAA", "uf": "SP", "foto": "", "fonte": ""},
            {"id": "sen-5", "casa": "senado", "cargo": "Senador(a)", "nome": "Beltrano", "partido": "BBB", "uf": "RJ", "foto": "", "fonte": ""}]
    desp = camara.parse_cota(read_csv_text(COTA), {"dep-1"})
    votac = [{"id": "sf-1", "casa": "senado", "data": "2025-05-01", "descricao": "Teste", "aprovada": True, "proposicao": None, "orientacoes": {}, "fonte": ""},
             {"id": "sf-2", "casa": "senado", "data": "2025-06-01", "descricao": "Teste", "aprovada": True, "proposicao": None, "orientacoes": {}, "fonte": ""}]
    votos = [{"votacao": "sf-1", "politico": "sen-5", "voto": "Sim", "partido": "BBB"}, {"votacao": "sf-2", "politico": "sen-5", "voto": "Ausente", "partido": "BBB"}]
    rec = {"dep-1": {2025: {"atuacao": {"autoria": 8, "plenario": [108, 13, 0]}}}, "sen-5": {2025: {"atuacao": {"autoria": 3}}}}
    aut = {"dep-1": {"2025": {"projetos": 2, "projetos_apoio": 5, "requerimentos": 1}}}  # chave em texto, como depois de um JSON
    montar({"politicos": pols, "despesas": desp, "votacoes": votac, "votos": votos, "empresas": {}, "recursos": rec, "autorias": aut},
           tmp_path, [2025])
    res = {r["id"]: r for r in json.loads((tmp_path / "politicos.json").read_text())}
    assert res["dep-1"]["por_ano"]["2025"]["atuacao"] == {"autoria": 8, "plenario": [108, 13, 0],
                                                          "projetos": 2, "projetos_apoio": 5, "requerimentos": 1}
    assert res["sen-5"]["por_ano"]["2025"]["atuacao"] == {"autoria": 3, "plenario": [1, 0, 1], "votacoes": 1}


def test_autorias_camara_separa_autor_principal_de_quem_so_assinou():
    tipos = {"1": "PL", "2": "PEC", "3": "REQ", "4": "RIC", "5": "RPD", "6": "PRL", "7": "PL"}
    autores = [
        {"idProposicao": "1", "idDeputadoAutor": "10", "ordemAssinatura": "1", "proponente": "1"},
        {"idProposicao": "1", "idDeputadoAutor": "20", "ordemAssinatura": "2", "proponente": "1"},  # coautor
        {"idProposicao": "2", "idDeputadoAutor": "20", "ordemAssinatura": "1", "proponente": "1"},
        {"idProposicao": "2", "idDeputadoAutor": "10", "ordemAssinatura": "35", "proponente": "0"},  # apoiador da PEC
        {"idProposicao": "3", "idDeputadoAutor": "10", "ordemAssinatura": "1", "proponente": "1"},
        {"idProposicao": "4", "idDeputadoAutor": "10", "ordemAssinatura": "1", "proponente": "1"},
        {"idProposicao": "4", "idDeputadoAutor": "20", "ordemAssinatura": "2", "proponente": "1"},  # coautor de requerimento: não conta
        {"idProposicao": "5", "idDeputadoAutor": "30", "ordemAssinatura": "1", "proponente": "1"},  # pedido de procedimento: não conta
        {"idProposicao": "6", "idDeputadoAutor": "30", "ordemAssinatura": "1", "proponente": "1"},  # parecer de relator: não conta
        {"idProposicao": "7", "idDeputadoAutor": "", "ordemAssinatura": "1", "proponente": "1"},    # autor é um órgão
        {"idProposicao": "1", "idDeputadoAutor": "10", "ordemAssinatura": "1", "proponente": "1"},  # linha repetida
    ]
    c = autorias.contar_camara(autores, tipos)
    assert c["10"] == {"projetos": 1, "projetos_apoio": 1, "requerimentos": 2}
    assert c["20"] == {"projetos": 1, "projetos_apoio": 1, "requerimentos": 0}
    assert c["30"] == {"projetos": 0, "projetos_apoio": 0, "requerimentos": 0}  # assinou só o que não contamos: aparece com zero
    assert set(c) == {"10", "20", "30"}


def test_autorias_senado_o_primeiro_nome_da_autoria_e_o_autor_principal():
    procs = [
        {"codigoMateria": 1, "identificacao": "PL 10/2025", "autoria": "Senador Flávio Arns (PSB/PR)"},
        {"codigoMateria": 2, "identificacao": "PEC 3/2025", "autoria": "Senador Fulano (PL/RJ), Senador Flavio Arns (PSB/PR)"},
        {"codigoMateria": 3, "identificacao": "RQS 99/2025", "autoria": "Líder do Governo Flávio Arns (PSB/PR), Senador Fulano (PL/RJ)"},
        {"codigoMateria": 4, "identificacao": "REQ 8/2025 - CDIR", "autoria": "Senador Flávio Arns (PSB/PR)"},
        {"codigoMateria": 5, "identificacao": "RQS 100/2025", "autoria": "Senador Fulano (PL/RJ), Senador Flávio Arns (PSB/PR)"},
        {"codigoMateria": 6, "identificacao": "OFS 1/2025", "autoria": "Senador Flávio Arns (PSB/PR)"},
        {"codigoMateria": 1, "identificacao": "PL 10/2025", "autoria": "Senador Flávio Arns (PSB/PR)"},  # repetido
    ]
    assert autorias.contar_senado(procs, "Flávio Arns") == {"projetos": 1, "projetos_apoio": 1, "requerimentos": 2}
    assert autorias.primeiro_autor("Senador A (PT/BA), Senadora B (PL/SP)") == "Senador A (PT/BA"


def test_autorias_sem_resposta_usa_o_resumo_anterior(tmp_path, monkeypatch):
    f = tmp_path / f"camara-2023-v{autorias.VERSAO}.json"
    f.write_text(json.dumps({"10": {"projetos": 4, "projetos_apoio": 1, "requerimentos": 0}}))
    import os
    os.utime(f, (0, 0))  # resumo velho: tenta baixar de novo

    def falha(*a, **k):
        raise RuntimeError("fora do ar")

    monkeypatch.setattr(autorias.util, "download", falha)
    monkeypatch.setattr(autorias.util, "get_json", falha)
    assert autorias.camara([2023, 2024], tmp_path) == {("dep-10", 2023): {"projetos": 4, "projetos_apoio": 1, "requerimentos": 0}}
    pols = [{"id": "dep-10", "casa": "camara"}, {"id": "sen-1", "casa": "senado", "nome": "Fulano"}]
    assert autorias.coletar(pols, [2023], tmp_path) == {"dep-10": {2023: {"projetos": 4, "projetos_apoio": 1, "requerimentos": 0}}}


def test_legislaturas_dos_anos():
    """A legislatura começa em 1º de fevereiro: janeiro de 2023 ainda é da 56ª."""
    from sa_etl import camara
    assert camara.legislaturas([2025, 2026]) == [57]
    assert camara.legislaturas([2023]) == [56, 57]
    assert camara.legislaturas([2026, 2027]) == [57, 58]


def test_suplente_que_saiu_hoje_nao_conta_como_cadeira():
    """No dia da troca a lista "em exercício" do Senado traz titular e suplente (19/11/2026, PI: 82 para 81 vagas)."""
    def sen(cod, nome, uf_ident, exercicios):
        ident = {"CodigoParlamentar": cod, "NomeParlamentar": nome, "SiglaPartidoParlamentar": "PSD"}
        if uf_ident:
            ident["UfParlamentar"] = uf_ident
        return {"IdentificacaoParlamentar": ident,
                "Mandato": {"UfParlamentar": "PI", "Exercicios": {"Exercicio": exercicios}}}
    data = {"ListaParlamentarEmExercicio": {"Parlamentares": {"Parlamentar": [
        sen("5016", "Titular", "PI", [{"DataInicio": "2026-11-19"},
                                      {"DataInicio": "2026-04-28", "DataFim": "2026-05-06"}]),
        sen("6369", "Suplente", None, [{"DataInicio": "2026-05-06", "DataFim": "2026-11-19",
                                        "DescricaoCausaAfastamento": "Retorno do titular"}]),
        sen("1", "Sem períodos", "SP", None),
    ]}}}
    out = {s["nome"]: s for s in senado.parse_senadores(data, hoje="2026-11-19")}
    assert out["Titular"]["em_exercicio"] is True
    assert out["Sem períodos"]["em_exercicio"] is True
    sup = out["Suplente"]
    assert sup["em_exercicio"] is False and sup["uf"] == "PI"
    assert sup["situacao"] == "Fora do exercício: Retorno do titular" and sup["situacao_desde"] == "2026-11-19"
    # Período que termina no futuro (ainda não saiu): continua no cargo
    out = {s["nome"]: s for s in senado.parse_senadores(data, hoje="2026-11-18")}
    assert out["Suplente"]["em_exercicio"] is True
