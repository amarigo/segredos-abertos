"""Arquivos de arrecadação da Receita no portal gov.br (Plone).

Causa real do #174 (12/2026), vista por sonda no GitHub Actions: com "Accept: application/json" (o cabeçalho que a
sessão usa para as APIs) o gov.br manda o pedido para a API do Plone, que responde 401 a quem não tem login; com
"Accept: */*" responde 200 com o CSV. O cache Varnish do gov.br às vezes devolvia a cópia guardada e escondia o erro.
"""
from fakegov import FakeGov, instalar
from sa_etl import fin_receita, util


def test_csv_da_receita_baixa_mesmo_com_o_gov_br_recusando_json(tmp_path, monkeypatch):
    gov = instalar(monkeypatch, FakeGov())
    util.AVISOS.clear()
    uf, cnae = fin_receita.baixar(tmp_path)
    assert uf is not None and cnae is not None, "os dois arquivos da Receita chegam"
    assert util.eh_csv(uf.read_bytes()) and util.eh_csv(cnae.read_bytes())
    assert not any("arrecadacao" in a for a in util.AVISOS), "sem aviso de cópia antiga"
    assert any("arrecadacao-estado.csv" in c for c in gov.chamadas)


def test_download_pede_qualquer_tipo_e_respeita_o_cabecalho_de_quem_chama(tmp_path, monkeypatch):
    pedidos = []

    def get(url, timeout=None, headers=None):
        pedidos.append(headers)

        class R:
            content = b"Ano;Mes\n2026;Jan\n"
        return R()

    monkeypatch.setattr(util, "get", get)
    util.download("https://exemplo.gov.br/a.csv", tmp_path / "a.csv")
    util.download("https://exemplo.gov.br/b.csv", tmp_path / "b.csv", headers={"Accept": "text/csv", "User-Agent": "x"})
    assert pedidos[0]["Accept"] == "*/*"
    assert pedidos[1] == {"Accept": "text/csv", "User-Agent": "x"}
