"""PNTP (Atricon) simulado: a API de arquivos do WordPress e os ZIPs do CDN, no formato real (conferido em 17/12/2026).

- A API (/wp-json/wp/v2/media) lista as bases de cada ciclo duas vezes: as enviadas em 08/2026 e as de 11/2026, que
  valem. Lista também a cartilha de cada ano e fotos com "cartilha" no nome.
- Cada ZIP tem a planilha de notas (avaliacoes_pntp_<ano>.xlsx) e uma pasta respostas/ grande, que não pode ser baixada:
  o CDN responde a pedidos de pedaços (Range) com HTTP 206, ETag e Last-Modified.
- Os textos vêm com o acento estragado, como na fonte ("S√£o Paulo").

Casos:
- São Paulo: nota conferida pelo tribunal na revisão; a câmara só tem a autoavaliação.
- Campinas: conferida na validação; a nota final é menor que a autoavaliação.
- Santa Bárbara D'Oeste: grafia diferente do TSE ("Santa Barbara d Oeste").
- Belo Horizonte: avaliada só em 2026; em 2025 não aparece.
- Um consórcio e uma estatal municipais (não são prefeitura nem câmara) e os órgãos estaduais de MG.
- Uma cidade que não existe no TSE ("Cidade Inventada").
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from xml.sax.saxutils import escape

API = "pntp.atricon.org.br"
CDN = "cdn.atricon.org.br"
ANOS = (2026, 2025)
COLS = ["ano_exercicio", "questionario_id", "entidade_id", "nome", "uf", "poder", "esfera", "autoavaliacao", "validacao",
        "revisao", "indice_avaliacao", "essenciais_avaliacao", "obrigatorios_avaliacao", "recomendados_avaliacao",
        "nivel_avaliacao", "indice_validacao", "essenciais_validacao", "obrigatorios_validacao", "recomendados_validacao",
        "nivel_validacao", "indice_revisao", "essenciais_revisao", "obrigatorios_revisao", "recomendados_revisao",
        "nivel_revisao", "indice_final", "nivel_final", "site"]


def estragar(s: str) -> str:
    """O acento como a fonte grava: UTF-8 lido como Mac Roman."""
    return s.encode("utf-8").decode("mac_roman")


def _org(i, nome, uf, poder, esfera, fases: dict, nivel: str, site="https://exemplo.gov.br") -> dict:
    r = {"entidade_id": i, "nome": nome, "uf": uf, "poder": poder, "esfera": esfera,
         "autoavaliacao": True, "validacao": "validacao" in fases, "revisao": "revisao" in fases, "site": site}
    for f in ("avaliacao", "validacao", "revisao"):
        if f in fases:
            r[f"indice_{f}"], r[f"essenciais_{f}"], r[f"nivel_{f}"] = fases[f], 100.0, nivel
    ultima = next(f for f in ("revisao", "validacao", "avaliacao") if f in fases)
    r["indice_final"], r["nivel_final"] = fases[ultima], nivel
    return r


def linhas(ano: int) -> list[dict]:
    ls = [
        _org(1, "Prefeitura Municipal de São Paulo", "SP", "Executivo", "Municipal",
             {"avaliacao": 99.1, "validacao": 90.0, "revisao": 96.4}, "Diamante", "https://prefeitura.sp.gov.br"),
        _org(2, "Câmara Municipal de São Paulo", "SP", "Legislativo", "Municipal", {"avaliacao": 88.0}, "Ouro"),
        _org(3, "Prefeitura Municipal de Campinas", "SP", "Executivo", "Municipal",
             {"avaliacao": 85.9, "validacao": 58.39}, "Intermediário"),
        _org(4, "Câmara Municipal de Campinas", "SP", "Legislativo", "Municipal", {"avaliacao": 70.0, "validacao": 40.0}, "Básico"),
        _org(5, "Prefeitura Municipal de Santa Barbara d Oeste", "SP", "Executivo", "Municipal",
             {"avaliacao": 60.0, "validacao": 77.0}, "Elevado"),
        _org(6, "Consórcio Intermunicipal de Saúde", "SP", "Consórcio", "Municipal", {"avaliacao": 50.0}, "Intermediário"),
        _org(7, "Câmara Municipal de Cidade Inventada", "SP", "Legislativo", "Municipal", {"avaliacao": 10.0}, "Inicial"),
        _org(8, "Governo do Estado de Minas Gerais", "MG", "Executivo", "Estadual", {"avaliacao": 95.0, "validacao": 92.0}, "Ouro"),
        _org(9, "Assembleia Legislativa de Minas Gerais", "MG", "Legislativo", "Estadual", {"avaliacao": 80.0}, "Prata"),
        _org(10, "Tribunal de Contas do Estado de Minas Gerais", "MG", "Tribunal de Contas", "Estadual",
             {"avaliacao": 100.0, "validacao": 100.0}, "Diamante"),
        _org(11, "Câmara Municipal de Belo Horizonte", "MG", "Legislativo", "Municipal",
             {"avaliacao": 0.0, "validacao": 0.0}, "Inexistente", ""),
    ]
    if ano != 2026:
        ls = [r for r in ls if "Belo Horizonte" not in r["nome"]]
    for r in ls:
        r["ano_exercicio"], r["questionario_id"] = ano, 40000 + r["entidade_id"]
    return ls


def xlsx(rows: list[dict], cols: list[str] | None = None) -> bytes:
    """Planilha .xlsx mínima, como o Excel grava: textos em sharedStrings, verdadeiro/falso com t="b"."""
    cols = cols or COLS
    comuns: list[str] = []

    def s(v: str) -> int:
        if v not in comuns:
            comuns.append(v)
        return comuns.index(v)

    def letra(i: int) -> str:
        out = ""
        i += 1
        while i:
            i, r = divmod(i - 1, 26)
            out = chr(65 + r) + out
        return out

    xml_rows = []
    for n, vals in enumerate([cols] + [[r.get(c) for c in cols] for r in rows], start=1):
        cells = []
        for i, v in enumerate(vals):
            ref = f"{letra(i)}{n}"
            if v is None:
                continue
            if isinstance(v, bool):
                cells.append(f'<c r="{ref}" t="b"><v>{int(v)}</v></c>')
            elif isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="s"><v>{s(estragar(str(v)) if n > 1 else str(v))}</v></c>')
        xml_rows.append(f'<row r="{n}">{"".join(cells)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    rel = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/workbook.xml", f'<workbook {ns} {rel}><sheets><sheet name="Avaliacoes" sheetId="1" r:id="rId9"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId9" Type="x" Target="worksheets/planilha1.xml"/></Relationships>')
        z.writestr("xl/worksheets/planilha1.xml", f'<worksheet {ns}><sheetData>{"".join(xml_rows)}</sheetData></worksheet>')
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>{"".join(f"<si><t>{escape(x)}</t></si>" for x in comuns)}</sst>')
    return buf.getvalue()


def zip_ciclo(ano: int) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        # respostas antes e depois da planilha, grandes: ler o ZIP inteiro seria um desperdício que o teste percebe
        z.writestr(f"dados_{ano}/respostas/respostas_AC_{ano}.xlsx", b"x" * 400_000)
        z.writestr(f"dados_{ano}/avaliacoes_pntp_{ano}.xlsx", xlsx(linhas(ano)))
        z.writestr(f"dados_{ano}/respostas/respostas_SP_{ano}.xlsx", b"y" * 400_000)
    return buf.getvalue()


def midias(busca: str) -> list[dict]:
    todas = []
    for ano in ANOS:
        todas.append({"id": ano, "source_url": f"https://{CDN}/2026/11/dados_pntp_{ano}.zip", "modified_gmt": "2026-11-30T20:12:14"})
        todas.append({"id": ano - 1000, "source_url": f"https://{CDN}/2026/08/dados_pntp_{ano}.zip", "modified_gmt": "2026-08-17T17:24:19"})
        todas.append({"id": ano + 1000, "source_url": f"https://{CDN}/2026/08/Cartilha-PNTP-{ano}.pdf", "modified_gmt": "2026-08-17T17:23:11"})
    todas.append({"id": 1, "source_url": f"https://{CDN}/2026/08/TCE-BA_cartilha_atricon.jpg", "modified_gmt": "2026-08-23T18:49:51"})
    return [m for m in todas if busca.lower() in m["source_url"].lower()]


class FakePNTP:
    def __init__(self):
        self.zips = {ano: zip_ciclo(ano) for ano in ANOS}
        self.etag = {ano: f'"etag-{ano}"' for ano in ANOS}
        self.ignora_range = False  # um CDN que manda o arquivo inteiro
        self.bytes_enviados = 0
        self.pedidos_zip = 0

    def responder(self, method: str, url: str, q: dict, headers: dict, resp) -> object | None:
        if API in url and "/wp-json/wp/v2/media" in url:
            if int(q.get("page", 1)) > 1:
                return resp(200, b"[]", url)
            return resp(200, json.dumps(midias(q.get("search", ""))).encode(), url)
        if API in url:  # a página de dados abertos: desafio do Cloudflare para robôs
            return resp(403, b"<!DOCTYPE html><title>Just a moment...</title>", url, "text/html")
        m = re.search(r"/2026/11/dados_pntp_(\d{4})\.zip$", url)
        if CDN in url and m and int(m.group(1)) in self.zips:
            dados = self.zips[int(m.group(1))]
            self.pedidos_zip += 1
            rg = re.fullmatch(r"bytes=(\d+)-(\d+)", headers.get("Range", ""))
            if rg and not self.ignora_range:
                a, b = int(rg.group(1)), min(int(rg.group(2)), len(dados) - 1)
                r = resp(206, dados[a:b + 1], url, "application/zip")
                r.headers["Content-Range"] = f"bytes {a}-{b}/{len(dados)}"
            else:
                r = resp(200, dados, url, "application/zip")
            self.bytes_enviados += len(r.content)
            r.headers["ETag"] = self.etag[int(m.group(1))]
            r.headers["Last-Modified"] = "Mon, 30 Nov 2026 20:12:14 GMT"
            return r
        if CDN in url:
            return resp(404, b"<html>404</html>", url, "text/html")
        return None
