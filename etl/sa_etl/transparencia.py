"""Nota de transparência dos portais públicos (PNTP): prefeitura e câmara de cada cidade do Brasil e órgãos de cada estado.

O Programa Nacional de Transparência Pública (PNTP), da Atricon com os Tribunais de Contas, dá a cada órgão público
uma nota de 0 a 100 para o portal de transparência, e um nível (de "Inexistente" a "Diamante"). A avaliação tem três
fases: o próprio órgão se avalia (autoavaliação), o Tribunal de Contas confere (validação) e, se o órgão recorre,
o tribunal revê (revisão). A nota que vale é `indice_final`, a da última fase feita.

Fonte: https://pntp.atricon.org.br/dados-abertos/ , um ZIP por ciclo (2022 em diante) no CDN da Atricon.
API primeiro: o PNTP não tem API de dados, as notas só existem como planilha (.xlsx) dentro do ZIP. Onde está cada
ZIP vem da API do site (WordPress, /wp-json/wp/v2/media); a página de dados abertos recusa robôs (Cloudflare).

Cada ZIP tem de 186 a 288 MB, quase tudo respostas do formulário por estado. A planilha de notas, que é o que
usamos, tem 1,6 MB. O CDN aceita pedidos de pedaços do arquivo (cabeçalho Range): lemos o índice do ZIP, no fim do
arquivo, e depois só a planilha. São uns 5 pedidos em vez de baixar 288 MB. Se o servidor um dia ignorar o Range,
a resposta traz o arquivo inteiro e lemos dele mesmo.

Dois defeitos da fonte, conferidos em 17/12/2026:
- Os textos vêm com o acento estragado ("Goi√°s" no lugar de "Goiás"): o UTF-8 foi lido como Mac Roman antes de
  gravar a planilha. `texto()` desfaz isso.
- A planilha não traz o código IBGE do município: a cidade é achada pelo nome do órgão ("Prefeitura Municipal de
  Itajubá", "Câmara Municipal de Itajubá") e pela UF, contra a lista de cidades do Quem me representa (TSE).

Cuidado ao mostrar: em boa parte dos órgãos a nota final é só a autoavaliação (o tribunal não conferiu). O site diz
isso ao lado de cada nota (`conferida`).
"""
from __future__ import annotations

import difflib
import email.utils
import io
import json
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from .util import MOTIVOS_FALHA, avisar, data_do_arquivo, get, get_json, norm_name, write_json

log = logging.getLogger("sa_etl.transparencia")

PAGINA = "https://pntp.atricon.org.br/dados-abertos/"
# Lista de arquivos do site (API REST do WordPress do PNTP). A página de dados abertos fica atrás de um desafio do
# Cloudflare que recusa robôs (HTTP 403, "Just a moment...", conferido em 17/12/2026); a API responde.
API_MIDIAS = "https://pntp.atricon.org.br/wp-json/wp/v2/media"
LINK_ZIP = re.compile(r"https://cdn\.atricon\.org\.br/[\w./-]*?/dados_pntp_(\d{4})\.zip")
LINK_CARTILHA = re.compile(r"https://cdn\.atricon\.org\.br/[\w./-]*?/[Cc]artilha-PNTP-(\d{4})\.pdf")
PLANILHA = re.compile(r"avaliacoes_pntp_\d+\.xlsx$")
FASES = ("revisao", "validacao", "avaliacao")  # da última para a primeira
# Faixas de cada nível pela Cartilha PNTP. Diamante, Ouro e Prata exigem 100% dos critérios essenciais: quem não
# atende fica em "Elevado" mesmo com nota alta. Os limites batem na planilha com folga de arredondamento.
NIVEIS = {"Diamante": (95, 100), "Ouro": (85, 95), "Prata": (75, 85), "Elevado": (75, 100),
          "Intermediário": (50, 75), "Básico": (30, 50), "Inicial": (0, 30), "Inexistente": (0, 1)}
_CAB = {"Accept": "*/*"}
PEDACO = 1 << 20  # tamanho de cada pedaço pedido ao CDN (1 MB)
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RELS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


# ---------------------------------------------------------------- texto e planilha

def texto(s):
    """Desfaz o acento estragado da fonte ("Itajub√°" -> "Itajubá"). Texto já certo fica como está."""
    if not isinstance(s, str) or not re.search(r"[√¬Ã]", s):
        return s
    try:
        return s.encode("mac_roman").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return s


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def ler_xlsx(raw: bytes) -> list[dict]:
    """Primeira aba de uma planilha .xlsx, como lista de dicionários (a primeira linha é o cabeçalho).
    Só com a biblioteca padrão: uma planilha é um ZIP de arquivos XML."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    comuns: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_NS}si"):
            comuns.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
    aba = "xl/worksheets/sheet1.xml"
    try:  # o caminho da primeira aba vem do workbook e das relações dele
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rid = wb.find(f"{_NS}sheets/{_NS}sheet").get(f"{_RELS}id")
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        alvo = next(r.get("Target") for r in rels if r.get("Id") == rid)
        aba = alvo.lstrip("/") if alvo.startswith("/") else f"xl/{alvo}"
    except (KeyError, AttributeError, StopIteration):
        pass
    linhas: list[list] = []
    for row in ET.fromstring(z.read(aba)).iter(f"{_NS}row"):
        vals: dict[int, object] = {}
        for c in row.iter(f"{_NS}c"):
            t, v = c.get("t"), c.find(f"{_NS}v")
            if t == "inlineStr":
                val: object = "".join(x.text or "" for x in c.iter(f"{_NS}t"))
            elif v is None or v.text is None:
                continue
            elif t == "s":
                val = comuns[int(v.text)]
            elif t == "b":
                val = v.text == "1"
            elif t in ("str", "e"):
                val = v.text
            else:
                f = float(v.text)
                val = int(f) if f.is_integer() and "." not in v.text and "E" not in v.text.upper() else f
            vals[_col(c.get("r"))] = val
        if vals:
            linhas.append([vals.get(i) for i in range(max(vals) + 1)])
    if not linhas:
        return []
    cab = [str(x or "").strip() for x in linhas[0]]
    return [{k: (r[i] if i < len(r) else None) for i, k in enumerate(cab) if k} for r in linhas[1:]]


# ---------------------------------------------------------------- leitura de pedaços do ZIP

class ArquivoRemoto(io.RawIOBase):
    """Um arquivo na internet lido aos pedaços (Range), para o zipfile abrir só o que precisa."""

    def __init__(self, url: str, tamanho: int):
        self.url, self.tamanho, self.pos, self.pedidos = url, tamanho, 0, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, pos, de=0):
        self.pos = pos if de == 0 else self.pos + pos if de == 1 else self.tamanho + pos
        return self.pos

    def readinto(self, b):
        if self.pos >= self.tamanho or not len(b):
            return 0
        fim = min(self.tamanho, self.pos + len(b)) - 1
        r = get(self.url, headers={**_CAB, "Range": f"bytes={self.pos}-{fim}"}, timeout=300)
        self.pedidos += 1
        if r.status_code != 206:
            raise ValueError(f"{self.url}: o servidor não devolveu o pedaço pedido (HTTP {r.status_code})")
        d = r.content
        b[:len(d)] = d
        self.pos += len(d)
        return len(d)


def _data(http: str) -> str:
    """'Mon, 30 Nov 2026 20:12:14 GMT' -> '2026-11-30' (dia em que a Atricon publicou o arquivo)."""
    try:
        return email.utils.parsedate_to_datetime(http).date().isoformat()
    except (TypeError, ValueError, IndexError):
        return ""


def versao(url: str) -> tuple[dict, bytes | None]:
    """ETag, data e tamanho do ZIP, com um pedido de 1 byte. Se o servidor ignorar o Range, devolve o arquivo
    inteiro (segundo valor), que então é lido direto."""
    r = get(url, headers={**_CAB, "Range": "bytes=0-0"}, timeout=600)
    m = re.search(r"/(\d+)$", r.headers.get("Content-Range", ""))
    v = {"etag": r.headers.get("ETag", ""), "modificado": _data(r.headers.get("Last-Modified", ""))}
    if r.status_code == 206 and m:
        return {**v, "tamanho": int(m.group(1))}, None
    return {**v, "tamanho": len(r.content)}, r.content


def planilha_do_zip(url: str, inteiro: bytes | None, tamanho: int) -> bytes:
    fonte = io.BytesIO(inteiro) if inteiro is not None else io.BufferedReader(ArquivoRemoto(url, tamanho), PEDACO)
    with zipfile.ZipFile(fonte) as z:
        nomes = [n for n in z.namelist() if PLANILHA.search(n)]
        if not nomes:
            raise ValueError(f"{url}: sem a planilha de avaliações (avaliacoes_pntp_*.xlsx)")
        return z.read(nomes[0])


# ---------------------------------------------------------------- notas

# Só as colunas que usamos ficam no cache (a planilha tem 28 a 31)
COLUNAS = ("entidade_id", "nome", "uf", "poder", "esfera", "autoavaliacao", "validacao", "revisao", "indice_avaliacao",
           "essenciais_avaliacao", "indice_validacao", "essenciais_validacao", "indice_revisao", "essenciais_revisao",
           "indice_final", "nivel_final", "site")


def _num(v) -> float | None:
    try:
        return round(float(v), 2) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _sim(v) -> bool:
    return v is True or str(v).strip().lower() in ("true", "1", "sim", "verdadeiro")


def fase(r: dict) -> str:
    """De qual fase é a nota final: revisão ou validação (conferidas pelo tribunal) ou autoavaliação."""
    if _sim(r.get("revisao")) and _num(r.get("indice_revisao")) is not None:
        return "revisao"
    if _sim(r.get("validacao")) and _num(r.get("indice_validacao")) is not None:
        return "validacao"
    return "avaliacao"


def _site(v) -> str:
    """Link do portal como a fonte escreve. Muitos vêm sem "http" ("www.avai.sp.gov.br"): ganham "http://" (o site
    passa para https sozinho, se tiver). Lixo ("nan", "chrome-extension://...") fica vazio."""
    s = re.sub(r"(?i)^(https?)://", lambda m: m.group(1).lower() + "://", str(v or "").strip())
    if re.match(r"(?i)^https?://[\w.-]+\.[a-z]{2,}", s):
        return s
    if re.match(r"(?i)^[\w-]+(\.[\w-]+)*\.[a-z]{2,}(:\d+)?(/\S*)?$", s):
        return "http://" + s
    return ""


def orgao(r: dict) -> dict:
    f = fase(r)
    return {
        "nome": texto(r.get("nome") or ""),
        "poder": texto(r.get("poder") or ""),
        "indice": _num(r.get("indice_final")),
        "nivel": texto(r.get("nivel_final") or ""),
        "fase": "autoavaliacao" if f == "avaliacao" else f,
        "conferida": f != "avaliacao",
        "indice_autoavaliacao": _num(r.get("indice_avaliacao")),
        "essenciais": _num(r.get(f"essenciais_{f}")),
        "site": _site(r.get("site")),
    }


_PREFIXO = re.compile(r"^(PREFEITURA|CAMARA)( MUNICIPAL| DE VEREADORES| DOS VEREADORES)?( DE| DO| DA| DOS| DAS| D)? ")


def _sem_cedilha(nome: str) -> str:
    """Ç soa como SS: assim Açu (PNTP) e Assú (TSE) ficam iguais."""
    return (texto(nome) or "").replace("ç", "ss").replace("Ç", "SS")


def chave(nome: str) -> str:
    return re.sub(r"[^A-Z]", "", norm_name(_sem_cedilha(nome)))


def chave_orgao(nome: str) -> tuple[str, str] | None:
    """"Prefeitura Municipal de Itajubá" -> ("prefeitura", "ITAJUBA"); outros órgãos -> None."""
    n = re.sub(r"[^A-Z ]", " ", norm_name(_sem_cedilha(nome)))
    n = re.sub(r"\s+", " ", n).strip()
    m = _PREFIXO.match(n)
    if not m:
        return None
    return ("prefeitura" if m.group(1) == "PREFEITURA" else "camara"), n[m.end():].replace(" ", "")


def fonetica(chave_: str) -> str:
    """Grafias que mudam entre o TSE e o PNTP: Arês/Arez, Açu/Assú, São Tomé/São Thomé, Gracho/Graccho."""
    k = chave_.replace("TH", "T").replace("Y", "I").replace("Z", "S").replace("CC", "C")
    return re.sub(r"(.)\1", r"\1", k)


def achar_cidade(uf: str, k: str, por_uf: dict[str, dict[str, str]]) -> str | None:
    """Código TSE da cidade: nome igual; senão, a mesma pronúncia; senão, um nome quase igual e sem rival
    (Santa Izabel/Isabel do Pará, Alvorada D'Oeste/do Oeste). Nenhuma dúvida vira cidade errada: fica de fora."""
    cs = por_uf.get(uf) or {}
    if k in cs:
        return cs[k]
    fon = [ue for kk, ue in cs.items() if fonetica(kk) == fonetica(k)]
    if len(fon) == 1:
        return fon[0]
    notas = sorted(((difflib.SequenceMatcher(None, k, kk).ratio(), ue) for kk, ue in cs.items()), reverse=True)[:2]
    if notas and notas[0][0] >= 0.9 and (len(notas) == 1 or notas[1][0] <= notas[0][0] - 0.1):
        return notas[0][1]
    return None


def enxugar(rows: list[dict]) -> list[dict]:
    """Só as colunas usadas, com o acento consertado: é o que fica no cache."""
    return [{k: texto(r.get(k)) for k in COLUNAS} for r in rows]


def _tipo(r: dict) -> str | None:
    """prefeitura, camara ou None (consórcio, estatal...). O poder conta mais que o nome."""
    if str(r.get("esfera") or "").lower() != "municipal":
        return None
    k = chave_orgao(r.get("nome") or "")
    poder = str(r.get("poder") or "").lower()
    if poder == "executivo" and k and k[0] == "prefeitura":
        return "prefeitura"
    if poder == "legislativo" and k and k[0] == "camara":
        return "camara"
    return None


def _media(rows: list[dict]) -> dict:
    ns = [x for x in (_num(r.get("indice_final")) for r in rows) if x is not None]
    return {"media": round(sum(ns) / len(ns), 2) if ns else None, "n": len(ns),
            "conferidas": sum(1 for r in rows if fase(r) != "avaliacao")}


def montar_ciclo(ano: int, info: dict, rows: list[dict], municipios: list[list[str]]) -> dict:
    """Um ciclo: a nota da prefeitura e da câmara de cada cidade (pelo código do TSE), os órgãos estaduais de cada UF
    e as médias de cada UF e do Brasil, para comparar."""
    por_uf: dict[str, dict[str, str]] = {}
    for ue, nome, uf in municipios:
        if ue != uf:
            por_uf.setdefault(uf, {})[chave(nome)] = ue
    por_cidade: dict[str, dict] = {}
    sem_cidade: list[str] = []
    repetidos: list[str] = []
    grupos: dict[tuple[str, str], list[dict]] = {}
    for r in rows:
        t = _tipo(r)
        uf = str(r.get("uf") or "").strip().upper()
        if t:
            grupos.setdefault((t, uf), []).append(r)
            ue = achar_cidade(uf, chave_orgao(r["nome"])[1], por_uf)
            if not ue:
                sem_cidade.append(f"{texto(r['nome'])} ({uf})")
                continue
            item = por_cidade.setdefault(ue, {})
            if t in item:
                repetidos.append(f"{texto(r['nome'])} ({uf})")
                continue
            item[t] = orgao(r)
    estaduais: dict[str, list[dict]] = {}
    for r in rows:
        if str(r.get("esfera") or "").lower() in ("estadual", "distrital"):
            estaduais.setdefault(str(r.get("uf") or "").strip().upper(), []).append(orgao(r))
    for lst in estaduais.values():
        lst.sort(key=lambda o: (o["poder"], o["nome"]))
    medias = {"brasil": {t: _media([r for (tt, _), rs in grupos.items() if tt == t for r in rs]) for t in ("prefeitura", "camara")},
              "uf": {}}
    for (t, uf), rs in grupos.items():
        medias["uf"].setdefault(uf, {})[t] = _media(rs)
    return {"ano": ano, "info": info, "cidades": por_cidade, "estaduais": estaduais, "medias": medias,
            "sem_cidade": sorted(sem_cidade), "repetidos": sorted(repetidos), "linhas": len(rows)}


# ---------------------------------------------------------------- coleta

def arquivos(midias: list[dict]) -> tuple[dict[int, str], dict[int, str]]:
    """Da lista de arquivos do site (API do WordPress): o ZIP mais novo de cada ciclo e a cartilha de cada ano.
    O site guarda versões antigas dos ZIPs (enviadas em 08/2026 e de novo em 11/2026): vale a mais recente."""
    zips: dict[int, tuple[str, str]] = {}
    cartilhas: dict[int, tuple[str, str]] = {}
    for m in midias:
        url, quando = str(m.get("source_url") or ""), str(m.get("modified_gmt") or m.get("date_gmt") or "")
        for regex, alvo in ((LINK_ZIP, zips), (LINK_CARTILHA, cartilhas)):
            x = regex.fullmatch(url)
            if x and (int(x.group(1)) not in alvo or quando > alvo[int(x.group(1))][1]):
                alvo[int(x.group(1))] = (url, quando)
    return {a: u for a, (u, _) in zips.items()}, {a: u for a, (u, _) in cartilhas.items()}


def _midias(busca: str) -> list[dict]:
    out: list[dict] = []
    for pag in range(1, 6):
        lote = get_json(API_MIDIAS, params={"search": busca, "per_page": 100, "page": pag})
        if not isinstance(lote, list):
            raise ValueError(f"API de arquivos do PNTP: resposta inesperada para {busca!r}")
        out += lote
        if len(lote) < 100:
            break
    return out


def _ler_guardado(arq: Path) -> dict | None:
    try:
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None
    except ValueError:
        return None


def ciclo(ano: int, url: str, pasta: Path) -> tuple[dict, list[dict]]:
    """Linhas de um ciclo. Só lê o ZIP de novo quando ele muda (ETag, data ou tamanho)."""
    arq = pasta / f"{ano}.json"
    guardado = _ler_guardado(arq)
    try:
        v, inteiro = versao(url)
        marca = [v["etag"], v["modificado"], v["tamanho"]]
        if guardado and guardado.get("versao") == marca and guardado.get("url") == url:
            return guardado["info"], guardado["linhas"]
        rows = ler_xlsx(planilha_do_zip(url, inteiro, v["tamanho"]))
        if not rows or not {"nome", "uf", "poder", "esfera", "indice_final", "nivel_final"} <= set(rows[0]):
            raise ValueError(f"planilha do ciclo {ano} sem as colunas esperadas")
        info = {"url": url, "modificado": v["modificado"], "linhas": len(rows)}
        linhas = enxugar(rows)
        write_json(arq, {"url": url, "versao": marca, "info": info, "linhas": linhas})
        return info, linhas
    except Exception as e:  # noqa: BLE001
        if not guardado:
            raise
        log.warning("PNTP %s: fonte falhou (%s); usando a cópia guardada", ano, e)
        MOTIVOS_FALHA[f"PNTP {ano}"] = f"{type(e).__name__}: {e}"[:300]
        avisar(f"Nota de transparência (PNTP) de {ano}: a fonte não respondeu; usando a cópia de {data_do_arquivo(arq)}")
        return guardado["info"], guardado["linhas"]


def _zips(pasta: Path) -> tuple[dict[int, str], dict[int, str]]:
    try:
        zips, _ = arquivos(_midias("dados_pntp"))
        _, cartilhas = arquivos(_midias("cartilha"))
        if not zips:
            raise ValueError("a API de arquivos do PNTP não lista mais as bases de dados")
        return zips, cartilhas
    except Exception as e:  # noqa: BLE001
        zips = {int(f.stem): g["url"] for f in pasta.glob("*.json") if f.stem.isdigit()
                for g in [_ler_guardado(f)] if g and g.get("url")}
        if not zips:
            raise
        MOTIVOS_FALHA["PNTP (lista de arquivos)"] = f"{type(e).__name__}: {e}"[:300]
        avisar("Nota de transparência (PNTP): a lista de arquivos não respondeu; usando os ciclos já guardados")
        return zips, {}


def coletar(saida: Path, cache: Path) -> dict:
    """Grava data/representantes/t/{código da cidade}.json e data/representantes/t/uf/{UF}.json.

    Fica dentro de representantes/ porque é lida pelas mesmas páginas (Quem me representa e, no Minas Nossa, a página
    de cada cidade), que já leem essa pasta do site nacional. Precisa de representantes/indice.json (lista de cidades)."""
    pasta = cache / "pntp"
    pasta.mkdir(parents=True, exist_ok=True)
    municipios = json.loads((saida / "representantes" / "indice.json").read_text(encoding="utf-8"))["municipios"]
    zips, cartilhas = _zips(pasta)
    ciclos = []
    for ano in sorted(zips, reverse=True):
        try:
            info, rows = ciclo(ano, zips[ano], pasta)
        except Exception as e:  # noqa: BLE001
            log.warning("PNTP %s: não deu para ler (%s)", ano, e)
            MOTIVOS_FALHA[f"PNTP {ano}"] = f"{type(e).__name__}: {e}"[:300]
            avisar(f"Nota de transparência (PNTP) de {ano}: o arquivo oficial não pôde ser lido nesta atualização")
            continue
        ciclos.append({**montar_ciclo(ano, info, rows, municipios), "cartilha": cartilhas.get(ano, "")})
    if not ciclos:
        raise RuntimeError("nenhum ciclo do PNTP pôde ser lido")
    return gravar(saida, ciclos, municipios)


def _cab(c: dict) -> dict:
    return {"ano": c["ano"], "arquivo": c["info"]["url"], "atualizado": c["info"].get("modificado", ""),
            "cartilha": c.get("cartilha", "")}


def gravar(saida: Path, ciclos: list[dict], municipios: list[list[str]]) -> dict:
    pasta = saida / "representantes" / "t"
    nomes = {ue: (nome, uf) for ue, nome, uf in municipios}
    fonte = {"pagina": PAGINA}
    n = 0
    for ue in sorted({ue for c in ciclos for ue in c["cidades"]}):
        nome, uf = nomes[ue]
        lista = [{**_cab(c), "prefeitura": c["cidades"].get(ue, {}).get("prefeitura"),
                  "camara": c["cidades"].get(ue, {}).get("camara")} for c in ciclos]
        write_json(pasta / f"{ue}.json", {"ue": ue, "nome": nome, "uf": uf, "fonte": fonte, "ciclos": lista})
        n += 1
    ufs = sorted({uf for c in ciclos for uf in [*c["estaduais"], *c["medias"]["uf"]]} & {uf for _, _, uf in municipios})
    for uf in ufs:
        write_json(pasta / "uf" / f"{uf}.json", {"uf": uf, "fonte": fonte, "ciclos": [
            {**_cab(c), "orgaos": c["estaduais"].get(uf, []), "media_uf": c["medias"]["uf"].get(uf, {}),
             "media_brasil": c["medias"]["brasil"]} for c in ciclos]})
    resumo = {"cidades": n, "estados": len(ufs), "ciclos": [{**_cab(c), "linhas": c["linhas"],
              "prefeituras": sum(1 for x in c["cidades"].values() if "prefeitura" in x),
              "camaras": sum(1 for x in c["cidades"].values() if "camara" in x),
              "sem_cidade": c["sem_cidade"][:50], "n_sem_cidade": len(c["sem_cidade"]),
              "repetidos": c["repetidos"][:50]} for c in ciclos]}
    write_json(pasta / "resumo.json", resumo)
    return resumo
