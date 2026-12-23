"""Confere os arquivos gerados antes de publicar o site.

Erros bloqueiam a publicação (o site continua com a versão anterior, que estava certa). Alertas aparecem no
resumo do GitHub Actions, mas não bloqueiam.

O que é conferido:
- Somas: cada total bate com a soma das suas partes (grupos, categorias, meses, anos, parlamentares, empresas).
- Votações: cada votação aparece uma vez, cada parlamentar vota uma vez em cada votação, e o placar bate com os votos.
- Empresas e donos: cada empresa recebeu a soma do que cada parlamentar pagou; a cadeia de holdings não repete empresa.
- Privacidade e segurança: nenhum CPF sem máscara; todo link é http(s); nomes de arquivo seguros.
- Tamanho: número mínimo de deputados e senadores, e queda brusca em relação à versão publicada antes.
- Páginas oficiais: quantos deputados têm o total da cota igual ao da página oficial (alerta).

Uso:
    python -m sa_etl.validar ../site/public/data [--anterior https://.../data/meta.json] [--ignorar-queda]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from .cnpj import MAX_NIVEL
from .medias import medias_da_casa
from .util import anotar, id_seguro

FINS = {"pessoa", "estrangeiro", "sem_socios", "sem_dados", "limite", "ciclo"}
CHAVES_LINK = {"url", "foto", "fonte"}
# "fonte" também guarda rótulos, não links: no placar do Senado, "ata" diz que o número oficial é o da ata da sessão
ROTULOS_FONTE = {"ata"}
# "foto" também pode ser uma foto oficial publicada junto dos dados (Minas Nossa: governador e vice, do TSE)
FOTO_LOCAL = re.compile(r"^fotos/tse/\d{4}/\d{6,15}\.jpg$")
CPF_ABERTO = re.compile(r"^\d{11}$|^\d{3}\.\d{3}\.\d{3}-\d{2}$")
CPF_NO_LINK = re.compile(r"(?:cnpjFornecedor|cpf)=\d{11}(?:&|$)", re.I)
NOME_ARQ = re.compile(r"^[A-Za-z0-9_-]+\.json$")

# Valores de produção. Os testes usam números menores.
MINIMOS = {"camara": 400, "senado": 70, "votacoes": 50}
QUEDA_MAXIMA = 0.2  # 20%


class Resultado:
    def __init__(self) -> None:
        self.erros: list[str] = []
        self.alertas: list[str] = []

    def erro(self, msg: str) -> None:
        if len(self.erros) < 500:
            self.erros.append(msg)

    def alerta(self, msg: str) -> None:
        if len(self.alertas) < 500:
            self.alertas.append(msg)

    @property
    def ok(self) -> bool:
        return not self.erros


def _ler(f: Path, r: Resultado) -> Any:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        r.erro(f"Arquivo faltando: {f.name}")
    except ValueError as e:
        r.erro(f"JSON inválido em {f}: {e}")
    return None


def _perto(a: float, b: float, n: int = 1) -> bool:
    """Igual, com tolerância para o arredondamento de centavos em n parcelas."""
    return abs((a or 0) - (b or 0)) <= 0.011 * max(n, 1) + 0.01


def _conferir_medias_casa(meta: dict, pols: list[dict], r: Resultado) -> None:
    """A média da Casa que o perfil mostra ao lado de cada número (medias.py). Taxas entre 0 e 1, valores positivos, e,
    no site nacional, igual à conta refeita com os políticos de politicos.json. No Minas Nossa ("recorte") a média é a
    da Casa inteira, copiada do nacional, e não dá para refazer só com os políticos de MG."""
    mc = meta.get("medias_casa")
    if not mc:
        return
    taxas = ("presenca_plenario", "fidelidade_partido", "alinhamento_governo")
    blocos = [(f"{a}/{c}", m) for a, cs in (mc.get("anos") or {}).items() for c, m in cs.items()]
    blocos += [(f"votos/{c}", m) for c, m in (mc.get("votos") or {}).items()]
    for onde, m in blocos:
        if "meses" in m and not 1 <= m["meses"] <= 12:
            r.erro(f"meta.medias_casa {onde}: período de {m['meses']} meses")
        for k, v in m.items():
            if k in ("meses", "min_votos"):
                continue
            if not v.get("n") or v["n"] < 1 or v.get("media") is None or v["media"] < 0 or (k in taxas and v["media"] > 1):
                r.erro(f"meta.medias_casa {onde} {k}: média fora do possível ({v})")
    if meta.get("recorte"):
        return
    meses = {a: next(iter(cs.values()))["meses"] for a, cs in (mc.get("anos") or {}).items() if cs}
    refeita = medias_da_casa(pols, meses)
    for a in meses:
        if refeita["anos"].get(a) != mc["anos"][a]:
            r.erro(f"meta.medias_casa {a}: diferente da conta refeita com politicos.json")
    if refeita["folga_meses"] != mc.get("folga_meses"):
        r.erro("meta.medias_casa: folga de meses diferente da usada na conta")
    if refeita["votos"] != (mc.get("votos") or {}):
        r.erro("meta.medias_casa votos: diferente da conta refeita com politicos.json")


def _varrer(x: Any, caminho: str, r: Resultado) -> None:
    """Procura links perigosos e CPFs sem máscara em qualquer lugar do JSON."""
    if isinstance(x, dict):
        for k, v in x.items():
            if (k in CHAVES_LINK and isinstance(v, str) and v and not re.match(r"^https?://", v, re.I)
                    and not (k == "fonte" and v in ROTULOS_FONTE) and not (k == "foto" and FOTO_LOCAL.match(v))):
                r.erro(f"Link que não é http(s) em {caminho}.{k}: {v[:80]!r}")
            elif k in CHAVES_LINK and isinstance(v, str) and CPF_NO_LINK.search(v):
                r.erro(f"CPF dentro de um link em {caminho}.{k}")
            elif k in ("doc", "cpf") and isinstance(v, str) and CPF_ABERTO.match(v.strip()):
                r.erro(f"CPF sem máscara em {caminho}.{k}")
            else:
                _varrer(v, f"{caminho}.{k}", r)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            _varrer(v, f"{caminho}[{i}]", r)


def validar(saida: Path, minimos: dict | None = None, anterior: dict | None = None,
            ignorar_queda: bool = False) -> Resultado:
    minimos = {**MINIMOS, **(minimos or {})}
    r = Resultado()
    meta = _ler(saida / "meta.json", r)
    pols = _ler(saida / "politicos.json", r)
    vots = _ler(saida / "votacoes.json", r)
    emps = _ler(saida / "empresas.json", r)
    parts = _ler(saida / "partidos.json", r)
    if not r.ok:
        return r
    anos = [str(a) for a in meta.get("anos", [])]

    # ---------------- nomes de arquivo
    for pasta in ("p", "p/notas", "p/agenda", "v", "e", "e/notas"):
        for f in (saida / pasta).glob("*.json") if (saida / pasta).exists() else []:
            if not NOME_ARQ.match(f.name):
                r.erro(f"Nome de arquivo inseguro: {pasta}/{f.name}")

    # ---------------- parlamentares
    ids = Counter(p["id"] for p in pols)
    for i, n in ids.items():
        if n > 1:
            r.erro(f"Parlamentar repetido em politicos.json: {i} ({n} vezes)")
    por_casa = Counter(p["casa"] for p in pols)
    for casa in ("camara", "senado"):
        if por_casa[casa] < minimos[casa]:
            r.erro(f"Poucos parlamentares da casa {casa}: {por_casa[casa]} (mínimo {minimos[casa]})")
    por_id = {p["id"]: p for p in pols}
    # Nota da cota ou voto de alguém que não está em politicos.json: o gasto ou o voto sumiu do site. Aconteceu com
    # quem saiu do cargo no meio do mandato (suplente que devolveu a vaga, licenciado), quando a lista só trazia
    # quem estava em exercício no dia da coleta.
    for fonte, x in (meta.get("fora_da_lista") or {}).items():
        r.erro(f"{fonte}: {x.get('linhas')} linha(s) de {x.get('parlamentares')} parlamentar(es) fora da lista de "
               f"parlamentares (R$ {x.get('valor', 0):.2f}), ex.: {', '.join(x.get('exemplos') or [])}. "
               "Os gastos e votos dessas pessoas ficariam fora do site.")

    soma_ano = Counter()
    for p in pols:
        pa = p.get("por_ano") or {}
        if not _perto(p["total"], sum(a["total"] for a in pa.values()), len(pa)):
            r.erro(f"{p['id']}: total {p['total']} diferente da soma dos anos")
        for ano, a in pa.items():
            soma_ano[ano] += a["total"]
            if not _perto(a["total"], sum((a.get("grupos") or {}).values()), 3):
                r.erro(f"{p['id']} {ano}: total {a['total']} diferente da soma dos grupos {a.get('grupos')}")
            custo = a["total"] + (a.get("salario") or 0) + (a.get("verba_gabinete") or 0) + (a.get("outros_gastos") or 0)
            if not _perto(a.get("custo_total", 0), custo, 4):
                r.erro(f"{p['id']} {ano}: custo_total {a.get('custo_total')} diferente de cota + salário + verba + outros ({custo:.2f})")
            if a["total"] < -0.01:
                r.alerta(f"{p['id']} {ano}: total negativo ({a['total']}): só devoluções no ano?")
        _conferir_politico(saida, p, r)

    if not _perto(meta.get("total_gasto", 0), sum(p["total"] for p in pols), len(pols)):
        r.erro(f"meta.total_gasto {meta.get('total_gasto')} diferente da soma dos parlamentares {sum(p['total'] for p in pols):.2f}")
    for ano in anos:
        if not _perto(meta.get("total_por_ano", {}).get(ano, 0), soma_ano[ano], len(pols)):
            r.erro(f"meta.total_por_ano[{ano}] diferente da soma dos parlamentares")
        temas = (meta.get("temas_por_ano") or {}).get(ano)
        if temas is not None and not _perto(sum(t["valor"] for t in temas), meta.get("total_por_ano", {}).get(ano, 0), len(temas) + 1):
            r.erro(f"meta.temas_por_ano[{ano}]: a soma dos temas (viagens, combustível...) é diferente do total do ano")
    if meta.get("contagens", {}).get("politicos") != len(pols):
        r.erro("meta.contagens.politicos diferente do número de parlamentares")
    _conferir_medias_casa(meta, pols, r)

    # ---------------- partidos
    for pt in parts:
        membros = [p for p in pols if p["casa"] == pt["casa"] and p["partido"] == pt["sigla"]]
        if pt["n"] != len(membros) or not _perto(pt["total"], sum(p["total"] for p in membros), len(membros)):
            r.erro(f"Partido {pt['casa']}/{pt['sigla']}: número de membros ou total não bate com os parlamentares")
        if "n_exercicio" in pt and pt["n_exercicio"] != sum(1 for p in membros if p.get("em_exercicio") is not False):
            r.erro(f"Partido {pt['casa']}/{pt['sigla']}: cadeiras (n_exercicio) não batem com quem está no cargo hoje")
    # Cadeiras: a soma das bancadas não passa do tamanho da Casa (513 deputados, 81 senadores; CF, arts. 45 e 46)
    for casa, vagas in (("camara", 513), ("senado", 81)):
        soma = sum(pt.get("n_exercicio", 0) for pt in parts if pt["casa"] == casa)
        if soma > vagas:
            r.erro(f"Partidos da casa {casa}: {soma} cadeiras somadas, mais que as {vagas} vagas")

    # ---------------- votações
    vids = Counter(v["id"] for v in vots)
    for i, n in vids.items():
        if n > 1:
            r.erro(f"Votação repetida em votacoes.json: {i} ({n} vezes)")
    if len(vots) < minimos["votacoes"]:
        r.erro(f"Poucas votações: {len(vots)} (mínimo {minimos['votacoes']})")
    for v in vots:
        d = _ler(saida / "v" / f"{v['id']}.json", r)
        if d is None:
            continue
        quem = Counter(x["politico"] for x in d.get("votos", []))
        rep = [k for k, n in quem.items() if n > 1]
        if rep:
            r.erro(f"Votação {v['id']}: parlamentares votando mais de uma vez: {rep[:5]}")
        cont = Counter(x["voto"] for x in d.get("votos", []))
        if v["sim"] != cont.get("Sim", 0) or v["nao"] != cont.get("Não", 0) or dict(cont) != d.get("contagem"):
            r.erro(f"Votação {v['id']}: placar (sim {v['sim']}, não {v['nao']}) não bate com os votos")
        pc = v.get("placar_casa")
        if pc and (pc["sim"] < v["sim"] or pc["nao"] < v["nao"]):
            r.alerta(f"Votação {v['id']}: placar oficial (sim {pc['sim']}, não {pc['nao']}) menor que os votos listados "
                     f"(sim {v['sim']}, não {v['nao']})")
        fora = [k for k in quem if k not in por_id]
        if fora:
            r.erro(f"Votação {v['id']}: votos de parlamentares desconhecidos: {fora[:5]}")
    # mesma casa, mesmo dia, mesma proposta, mesma descrição e mesmo placar: provavelmente a mesma votação duas vezes
    assin = Counter((v["casa"], v["data"], json.dumps(v.get("proposicao"), sort_keys=True), v.get("descricao"), v["sim"], v["nao"])
                    for v in vots)
    dup = sum(n - 1 for n in assin.values() if n > 1)
    if dup:
        r.alerta(f"{dup} votações com mesma casa, dia, proposta, descrição e placar (podem ser repetidas)")

    # ---------------- empresas
    vistos = Counter(e["cnpj"] for e in emps)
    for c, n in vistos.items():
        if n > 1:
            r.erro(f"Empresa repetida em empresas.json: {c}")
    if [e["total"] for e in emps] != sorted((e["total"] for e in emps), reverse=True):
        r.erro("empresas.json fora de ordem (deveria estar do maior para o menor total)")
    for e in emps:  # a soma dos anos tem que bater com o total (as listas do site mostram o ano escolhido)
        if "por_ano" in e and abs(sum(x["valor"] for x in e["por_ano"].values()) - e["total"]) > 0.05:
            r.erro(f"Empresa {e['cnpj']}: soma dos anos diferente do total em empresas.json")
    todas_f = saida / "empresas-todas.json"
    if todas_f.exists():  # os totais do site somam TODAS as empresas pagas pela cota, sem corte
        todas = json.loads(todas_f.read_text(encoding="utf-8"))
        for a, t in (meta.get("empresas_por_ano") or {}).items():
            soma = sum(x[2][a][0] for x in todas if a in x[2] and x[2][a][0] > 0)
            if abs(soma - t["valor"]) > 1:
                r.erro(f"Empresas {a}: o total do site ({t['valor']:.2f}) não bate com a soma de todas as empresas ({soma:.2f})")
        if len({x[0] for x in todas}) != len(todas):
            r.erro("empresas-todas.json com empresa repetida")
        if emps and len(todas) < len(emps):
            r.erro("empresas-todas.json tem menos empresas que a lista da página")
    for f in sorted((saida / "e").glob("*.json")) if (saida / "e").exists() else []:
        _conferir_empresa(saida, f, por_id, r)

    # ---------------- emendas
    _conferir_emendas(saida, r)

    # ---------------- incentivos (pagamentos a empresas e renúncia fiscal)
    _conferir_incentivos(saida, r)

    # ---------------- arrecadação e gastos (primeira aba)
    _conferir_financas(saida, r)

    # ---------------- projetos em andamento (aba de votações)
    _conferir_tramitacao(saida, r)

    # ---------------- julgamentos do STF (aba de votações)
    _conferir_tribunais(saida, r)
    # antes da campanha: se a fonte mudou o formato, este é o motivo que aparece primeiro (e vai para o aviso)
    _conferir_formato_cota(meta, r)
    _conferir_campanha(saida, r)
    _conferir_gabinetes(saida, pols, r)
    _conferir_historico(saida, r)
    _conferir_patrimonio(saida, r)
    _conferir_representantes(saida, r)
    _conferir_transparencia(saida, r)

    # ---------------- punições oficiais (CEIS, CNEP, CEAF, TCU)
    _conferir_sancoes(saida, pols, r)

    # ---------------- privacidade e links (em todos os arquivos)
    for f in sorted(saida.rglob("*.json")):
        x = _ler(f, r)
        if x is not None:
            _varrer(x, str(f.relative_to(saida)), r)

    # ---------------- páginas oficiais (alerta)
    for ano in anos:
        com = [p for p in pols if p["casa"] == "camara" and (p["por_ano"].get(ano) or {}).get("cota_oficial") is not None]
        if not com:
            continue
        def compara(a):
            return a["total"] - (a.get("fora_do_periodo") or 0)
        dif = [p for p in com if abs(p["por_ano"][ano]["cota_oficial"] - compara(p["por_ano"][ano]))
               > max(50, 0.005 * abs(compara(p["por_ano"][ano])))]
        if len(dif) > 0.1 * len(com):
            r.alerta(f"{ano}: {len(dif)} de {len(com)} deputados com total da cota diferente da página oficial")

    # ---------------- queda em relação à versão publicada
    if anterior:
        _comparar_anterior(meta, anterior, r, ignorar_queda)
    for a in meta.get("avisos") or []:
        r.alerta(f"Aviso da coleta: {a}")
    return r


def _conferir_politico(saida: Path, p: dict, r: Resultado) -> None:
    d = _ler(saida / "p" / f"{p['id']}.json", r)
    if d is None:
        return
    for ano, a in (d.get("anos") or {}).items():
        resumo = (p.get("por_ano") or {}).get(ano) or {}
        if not _perto(a["total"], resumo.get("total", 0)):
            r.erro(f"{p['id']} {ano}: total do detalhe ({a['total']}) diferente do resumo ({resumo.get('total')})")
        cats = a.get("categorias") or []
        if not _perto(a["total"], sum(c["valor"] for c in cats), len(cats)):
            r.erro(f"{p['id']} {ano}: soma das categorias diferente do total")
        meses = a.get("meses") or []
        if not _perto(a["total"], sum(m["valor"] for m in meses), len(meses)):
            r.erro(f"{p['id']} {ano}: soma dos meses diferente do total")
        if any(not 1 <= m["mes"] <= 12 for m in meses):
            r.alerta(f"{p['id']} {ano}: despesa com mês fora de 1 a 12")
        _conferir_notas_politico(saida, p["id"], ano, a, r)
        if a.get("agenda"):
            _conferir_agenda(saida, p["id"], ano, a["agenda"], r)
    vs = Counter(v["votacao"] for v in d.get("votos") or [])
    if any(n > 1 for n in vs.values()):
        r.erro(f"{p['id']}: a mesma votação aparece mais de uma vez nos votos")
    if d.get("n_votos") != len(d.get("votos") or []):
        r.erro(f"{p['id']}: n_votos diferente da lista de votos")


def _conferir_agenda(saida: Path, pid: str, ano: str, resumo: dict, r: Resultado) -> None:
    """Calendário dia a dia (p/agenda/{id}-{ano}.json): o resumo bate com o arquivo, e cada ponto para conferir aponta
    para um dia com presença registrada em Brasília e uma nota de empresa (CNPJ) de outro estado."""
    x = _ler(saida / "p" / "agenda" / f"{pid}-{ano}.json", r)
    if x is None:
        return
    if x.get("resumo") != resumo:
        r.erro(f"{pid} {ano}: resumo do calendário diferente do arquivo p/agenda")
    dias = x.get("dias") or {}
    for c in x.get("conferir") or []:
        evs = {e[6]: e for e in (dias.get(c.get("data")) or {}).get("e") or []}
        if (not c.get("eventos") or any(not (evs.get(i) or [0] * 7)[5] for i in c["eventos"])
                or len(str(c.get("doc", ""))) != 14 or c.get("uf") in ("", "DF")):
            r.erro(f"{pid} {ano}: ponto para conferir em {c.get('data')} sem presença em Brasília ou sem fornecedor de outro estado")


def _conferir_notas_politico(saida: Path, pid: str, ano: str, a: dict, r: Resultado) -> None:
    """Lista completa de notas (p/notas/{id}-{ano}.json): todas as notas somadas, mais os valores sem nota que o site
    completa com a página oficial, dão o total do ano. Uma nota que faltasse no arquivo sumiria da lista do site."""
    if "n_notas" not in a:  # versão antiga dos dados, sem a lista completa
        return
    f = saida / "p" / "notas" / f"{pid}-{ano}.json"
    if not a["n_notas"]:
        return
    x = _ler(f, r)
    if x is None:
        return
    ns = x.get("notas") or []
    if len(ns) != a["n_notas"]:
        r.erro(f"{pid} {ano}: {len(ns)} notas na lista completa, mas o resumo diz {a['n_notas']}")
    i_cat, i_valor = x["colunas"].index("categoria"), x["colunas"].index("valor")
    if any(n[i_cat] not in (x.get("temas") or {}) for n in ns):
        r.erro(f"{pid} {ano}: nota com tipo de despesa sem tema na lista completa")
    sem_nota = sum(m["valor"] for m in a.get("sem_nota_meses") or [])
    if not _perto(a["total"], sum(n[i_valor] for n in ns) + sem_nota, len(ns)):
        r.erro(f"{pid} {ano}: soma da lista completa de notas diferente do total ({a['total']})")


def _conferir_empresa(saida: Path, f: Path, por_id: dict, r: Resultado) -> None:
    e = _ler(f, r)
    if e is None:
        return
    c = e.get("cnpj", "")
    if f.stem != c or not re.fullmatch(r"\d{14}", c):
        r.erro(f"Arquivo de empresa com CNPJ inválido: {f.name}")
        return
    pag = e.get("pagadores") or []
    if not _perto(e["total"], sum(x["valor"] for x in pag), len(pag)):
        r.erro(f"Empresa {c}: total {e['total']} diferente da soma dos pagadores")
    if any(x["politico"] not in por_id for x in pag):
        r.erro(f"Empresa {c}: pagador que não está na lista de parlamentares")
    pm = e.get("por_mes") or []
    if pm and not _perto(e["total"], sum(x["valor"] for x in pm), len(pm)):
        r.erro(f"Empresa {c}: total diferente da soma mensal")
    soma_notas, n_notas = 0.0, 0
    for ano, n in (e.get("notas_por_ano") or {}).items():
        notas = _ler(saida / "e" / "notas" / f"{c}-{ano}.json", r) or []
        if len(notas) != n:
            r.erro(f"Empresa {c} {ano}: {len(notas)} notas no arquivo, {n} no resumo")
        soma_notas += sum(x[3] for x in notas)
        n_notas += len(notas)
        # cada nota: [data, parlamentar, categoria, valor, link, tipo de link, detalhe]
        for x in notas:
            if x[4] and (not re.match(r"^https?://", x[4], re.I) or CPF_NO_LINK.search(x[4])):
                r.erro(f"Empresa {c} {ano}: link de nota inseguro (não é http(s) ou leva CPF): {x[4][:80]!r}")
            if x[1] not in por_id:
                r.erro(f"Empresa {c} {ano}: nota de parlamentar desconhecido {x[1]}")
                break
    if e.get("n_notas") is not None and (n_notas != e["n_notas"] or not _perto(soma_notas, e["total"], n_notas)):
        r.erro(f"Empresa {c}: as notas (R$ {soma_notas:.2f}, {n_notas}) não batem com o total (R$ {e['total']})")
    for k in ("governo", "renuncia"):
        x = e.get(k)
        if x and not _perto(x["total"], sum((x.get("por_ano") or {}).values()), len(x.get("por_ano") or {})):
            r.erro(f"Empresa {c}: total de {k} ({x['total']}) diferente da soma dos anos")
    for d in e.get("donos_finais") or []:
        cadeia = [x["cnpj"][:8] for x in d.get("cadeia") or []]
        if d.get("fim") not in FINS:
            r.erro(f"Empresa {c}: dono final com fim desconhecido {d.get('fim')!r}")
        if len(cadeia) > MAX_NIVEL + 1:
            r.erro(f"Empresa {c}: cadeia de holdings maior que o limite ({len(cadeia)})")
        if d.get("fim") != "ciclo" and (len(set(cadeia)) != len(cadeia) or c[:8] in cadeia):
            r.erro(f"Empresa {c}: cadeia de holdings repete empresa sem marcar ciclo")


def _conferir_emendas(saida: Path, r: Resultado) -> None:
    pasta = saida / "emendas"
    if not (pasta / "anos.json").exists():
        r.alerta("Sem dados de emendas (emendas/anos.json)")
        return
    idx = _ler(pasta / "anos.json", r) or {}
    for ano in idx.get("anos", []):
        d = _ler(pasta / f"{ano}.json", r)
        if d is None:
            continue
        t = d["total"]
        for nome, lista in (("tipo", d.get("por_tipo") or []), ("área", d.get("por_area") or [])):
            if not _perto(t["empenhado"], sum(x["empenhado"] for x in lista), len(lista)) or \
                    not _perto(t["pago"], sum(x["pago"] for x in lista), len(lista)):
                r.erro(f"Emendas {ano}: soma por {nome} diferente do total")
        if t["pago"] - t["empenhado"] > 0.01 * max(t["empenhado"], 1):
            r.alerta(f"Emendas {ano}: pago (inclui restos a pagar de anos anteriores) maior que o empenhado")
        fav = d.get("favorecidos")
        if fav:
            cats = fav.get("por_categoria") or []
            if not _perto(fav["total"], sum(x["valor"] for x in cats), len(cats)):
                r.erro(f"Emendas {ano}: total dos favorecidos diferente da soma por categoria")
    for f in sorted((pasta / "destino").glob("*.json")) if (pasta / "destino").exists() else []:
        _conferir_destino_pix(f, r)


def _conferir_destino_pix(f: Path, r: Resultado) -> None:
    """Emendas Pix no Transferegov (transferegov.py): a lista soma o detalhe, e nenhum CPF vai como CNPJ."""
    d = _ler(f, r)
    if d is None:
        return
    lista = d.get("beneficiarios") or []
    if not _perto(d["valor"], sum(x["valor"] for x in lista), len(lista)) or \
            not _perto(d["gasto"], sum(x["gasto"] for x in lista), len(lista)):
        r.erro(f"Emendas Pix {f.stem}: total diferente da soma das prefeituras e estados")
    for b in lista:
        det = _ler(f.parent / f.stem / f"{b['cnpj']}.json", r) if re.fullmatch(r"\d{14}", b.get("cnpj", "")) else None
        if det is None:
            r.erro(f"Emendas Pix {f.stem}: sem o detalhe de {b.get('cnpj')!r}")
            continue
        planos = det.get("planos") or []
        if not _perto(det["valor"], sum(p["valor"] for p in planos), len(planos)) or not _perto(det["valor"], b["valor"]):
            r.erro(f"Emendas Pix {f.stem}/{b['cnpj']}: valor diferente da soma dos planos de ação")
        for p in planos:
            gastos = p.get("gastos") or []
            if not _perto(p["gasto"], sum(g["valor"] for g in gastos), len(gastos)):
                r.erro(f"Emendas Pix {f.stem}/{b['cnpj']}: plano {p.get('plano')} com gasto diferente da soma dos pagamentos")
            if any(g.get("cnpj") and not re.fullmatch(r"\d{14}", g["cnpj"]) for g in gastos):
                r.erro(f"Emendas Pix {f.stem}/{b['cnpj']}: documento de quem recebeu que não é CNPJ")


def _conferir_incentivos(saida: Path, r: Resultado) -> None:
    pasta = saida / "incentivos"
    if not (pasta / "indice.json").exists():
        r.alerta("Sem dados da página de incentivos (incentivos/indice.json)")
        return
    idx = _ler(pasta / "indice.json", r) or {}
    for ano in idx.get("anos", []):
        d = _ler(pasta / f"{ano}.json", r) or {}
        p = d.get("pagamentos")
        if p:
            cats = p.get("por_categoria") or []
            if not _perto(p["total"], sum(x["valor"] for x in cats), len(cats)):
                r.erro(f"Incentivos {ano}: total dos pagamentos diferente da soma por categoria")
            top = [x["valor"] for x in p.get("top") or []]
            if top != sorted(top, reverse=True) or (top and top[0] > p["total"] + 0.01):
                r.erro(f"Incentivos {ano}: lista dos que mais receberam fora de ordem ou maior que o total")
            dest = p.get("destino")
            if dest:
                if not _perto(dest["privado"]["total"], p["total"], 1):
                    r.erro(f"Incentivos {ano}: total privado do destino diferente do total dos pagamentos")
                esf = dest["publico"].get("por_esfera") or []
                if not _perto(dest["publico"]["total"], sum(x["valor"] for x in esf), len(esf)):
                    r.erro(f"Incentivos {ano}: total público diferente da soma por esfera")
        em = d.get("emendas")
        if em:
            soma = sum(x["valor"] for x in em.get("politicos") or []) + sum(x["valor"] for x in em.get("coletivos") or [])
            if em.get("n_politicos", 0) <= len(em.get("politicos") or []) and len(em.get("coletivos") or []) < 40 \
                    and not _perto(em["total"], soma, len(em.get("politicos") or []) + 1):
                r.erro(f"Incentivos {ano}: total das emendas a empresas diferente da soma por parlamentar")
            ps = em.get("partidos") or []
            if sum(x["valor"] for x in ps) > em["total"] + 0.01 * max(len(ps), 1):
                r.erro(f"Incentivos {ano}: soma dos partidos maior que o total das emendas a empresas")
    for x in idx.get("anos_renuncia", []):
        d = _ler(pasta / f"renuncia-{x['ano']}.json", r) or {}
        if not d:
            continue
        for nome, lista in (("estado", [[u, v] for u, v, *_ in d.get("por_uf") or []]),
                            ("setor", [[s["setor"], s["valor"]] for s in d.get("por_setor") or []])):
            if not _perto(d["total"], sum(v for _, v in lista), len(lista)):
                r.erro(f"Renúncia {x['ano']}: soma por {nome} diferente do total")
        top = [e["valor"] for e in d.get("top") or []]
        if top != sorted(top, reverse=True):
            r.erro(f"Renúncia {x['ano']}: lista das empresas fora de ordem")


DOCS_OFICIAIS = ("https://www.camara.leg.br/", "https://legis.senado.leg.br/", "https://legis.senado.gov.br/")


def _conferir_tramitacao(saida: Path, r: Resultado) -> None:
    """Cada proposta tem link oficial e id seguro, sem repetição; a agenda só aponta para propostas da lista."""
    f = saida / "tramitacao.json"
    if not f.exists():
        r.alerta("Sem a lista de projetos em andamento (tramitacao.json)")
        return
    d = _ler(f, r) or {}
    ids = Counter(i.get("id") for i in d.get("itens", []))
    for i, n in ids.items():
        if n > 1:
            r.erro(f"Projeto em andamento repetido: {i} ({n} vezes)")
    for i in d.get("itens", []):
        if not id_seguro(i.get("id")):
            r.erro(f"Projeto em andamento com id inválido: {i.get('id')!r}")
        if not str(i.get("url") or "").startswith(("https://www.camara.leg.br/", "https://www25.senado.leg.br/")):
            r.erro(f"Projeto em andamento sem link oficial: {i.get('id')}")
        if not i.get("grupos"):
            r.erro(f"Projeto em andamento sem motivo para estar na lista: {i.get('id')}")
        # Argumento a favor ou contra só com link para o documento oficial de onde o trecho foi copiado
        deb = i.get("debate") or {}
        for a in (deb.get("favor") or []) + (deb.get("contra") or []):
            if not str(a.get("url") or "").startswith(DOCS_OFICIAIS):
                r.erro(f"Argumento sem documento oficial em {i.get('id')}: {a.get('url')!r}")
        # Contra em notícia: link https para a notícia original, veículo e frase copiada; nunca site oficial
        # (documento oficial entra como argumento acima) e nunca no lugar de um documento oficial contra
        nots = deb.get("noticias_contra") or []
        if nots and deb.get("contra"):
            r.erro(f"Notícia contra mostrada em {i.get('id')}, que já tem documento oficial contra")
        for n in nots:
            u = str(n.get("url") or "")
            if not u.startswith("https://") and not u.startswith("http://") or u.startswith(DOCS_OFICIAIS):
                r.erro(f"Notícia contra sem link para a publicação original em {i.get('id')}: {u!r}")
            if not n.get("veiculo") or not n.get("trechos"):
                r.erro(f"Notícia contra sem veículo ou sem trecho copiado em {i.get('id')}: {u!r}")
    for ev in d.get("agenda", []):
        fora = [x for x in ev.get("itens", []) if x not in ids]
        if fora:
            r.erro(f"Agenda {ev.get('id')} aponta para propostas que não estão na lista: {fora[:3]}")


def _conferir_tribunais(saida: Path, r: Resultado) -> None:
    """Cada julgamento tem link oficial do STF, ministros sem repetição e placar igual à soma dos votos mostrados."""
    f = saida / "tribunais.json"
    if not f.exists():
        r.alerta("Sem os julgamentos do STF (tribunais.json)")
        return
    d = _ler(f, r) or {}
    ids = Counter(j.get("id") for j in d.get("julgamentos", []))
    for i, n in ids.items():
        if n > 1:
            r.erro(f"Julgamento do STF repetido: {i} ({n} vezes)")
    for j in d.get("julgamentos", []):
        if not str(j.get("link") or "").startswith("https://portal.stf.jus.br/"):
            r.erro(f"Julgamento do STF sem link oficial: {j.get('id')}")
        votos = j.get("votos") or []
        nomes = [v.get("ministro") for v in votos]
        if len(nomes) != len(set(nomes)):
            r.erro(f"Julgamento do STF com ministro repetido: {j.get('id')}")
        if len(votos) > 11:
            r.erro(f"Julgamento do STF com mais de 11 votos: {j.get('id')} ({len(votos)})")
        if sum((j.get("placar") or {}).values()) != len(votos):
            r.erro(f"Placar do julgamento do STF não bate com os votos: {j.get('id')}")
        o = j.get("objeto")
        if o:
            # O que está em julgamento: frase do relatório oficial, só nas ações contra leis e atos (em RE e ação
            # rescisória o relatório pode citar pessoas comuns), com o link do relatório e sem CPF
            if not str(o.get("link") or "").startswith("https://digital.stf.jus.br/"):
                r.erro(f"Julgamento do STF com resumo sem o link do relatório oficial: {j.get('id')}")
            if j.get("classe") not in ("ADI", "ADC", "ADO", "ADPF", "ACO"):
                r.erro(f"Julgamento do STF com frase do relatório numa classe que pode citar pessoas comuns: {j.get('id')}")
            if not o.get("texto") or any(CPF_EM_TEXTO.search(o.get(k) or "") for k in ("texto", "simples")):
                r.erro(f"Julgamento do STF com resumo vazio ou com número parecido com CPF: {j.get('id')}")


CPF_EM_TEXTO = re.compile(r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)")
CPF_MASCARADO = re.compile(r"^\*\*\*\.\d{3}\.\d{3}-\*\*$")


def _conferir_campanha(saida: Path, r: Resultado) -> None:
    """Dinheiro da campanha (campanha.py): as partes somam o total, nenhum CPF aparece (nem dentro de nomes, como o TSE
    às vezes publica), doador ligado a sócio sempre com o CPF mascarado, e a lista geral bate com os perfis."""
    f = saida / "campanha.json"
    if not f.exists():
        r.alerta("Sem o dinheiro da campanha (campanha.json)")
        return
    geral = _ler(f, r) or {}
    n_perfis = 0
    for g in sorted((saida / "p" / "campanha").glob("*.json")) if (saida / "p" / "campanha").exists() else []:
        d = _ler(g, r) or {}
        n_perfis += len(d.get("ligacoes") or [])
        for c in d.get("campanhas") or []:
            rc, dp = c.get("receitas") or {}, c.get("despesas") or {}
            if not _perto(sum(v for _, v in rc.get("por_origem") or []), rc.get("total", 0), len(rc.get("por_origem") or [])):
                r.erro(f"Campanha {g.stem} {c.get('ano')}: as origens não somam o total recebido")
            if not _perto(rc.get("financeiro", 0) + rc.get("estimavel", 0), rc.get("total", 0), 2):
                r.erro(f"Campanha {g.stem} {c.get('ano')}: dinheiro + estimável não somam o total recebido")
            if not _perto(sum(v for _, v in dp.get("por_tipo") or []), dp.get("total", 0), len(dp.get("por_tipo") or [])):
                r.erro(f"Campanha {g.stem} {c.get('ano')}: os tipos de despesa não somam o total contratado")
            if not str(c.get("fonte") or "").startswith("https://dadosabertos.tse.jus.br/"):
                r.erro(f"Campanha {g.stem} {c.get('ano')}: sem link para o conjunto de dados do TSE")
            for x in (c.get("doadores") or []) + (c.get("originarios") or []) + (c.get("fornecedores") or []):
                for k in ("nome", "como", "tipo"):
                    if CPF_EM_TEXTO.search(str(x.get(k) or "")):
                        r.erro(f"Campanha {g.stem} {c.get('ano')}: CPF dentro do texto ({k})")
        for x in d.get("ligacoes") or []:
            if x.get("tipo") == "doador_socio" and not CPF_MASCARADO.match(str((x.get("doador") or {}).get("doc") or "")):
                r.erro(f"Campanha {g.stem}: doador ligado a sócio sem CPF mascarado")
            if not (x.get("cota") or x.get("emendas")):
                r.erro(f"Campanha {g.stem}: ligação sem dinheiro do mandato ({x.get('tipo')})")
            elif (x.get("cota") or 0) < 0 or (x.get("emendas") or 0) < 0:
                # pode ser só devolução de passagem; o caso em massa (sinal trocado na fonte) é erro em _conferir_formato_cota
                r.alerta(f"Campanha {g.stem}: ligação com dinheiro do mandato negativo ({x.get('tipo')})")
            if not (saida / "e" / f"{(x.get('empresa') or {}).get('cnpj')}.json").exists():
                r.erro(f"Campanha {g.stem}: ligação com empresa sem página ({(x.get('empresa') or {}).get('cnpj')})")
    if n_perfis != len(geral.get("ligacoes") or []):
        r.erro(f"Campanha: a lista geral tem {len(geral.get('ligacoes') or [])} ligações e os perfis somam {n_perfis}")
    # A lista de quem tem a aba (campanha-perfis.json) é o que o site usa para dizer "sem candidatura achada":
    # um perfil na lista sem o arquivo apareceria como erro de carregamento; um arquivo fora da lista ficaria escondido.
    pasta = saida / "p" / "campanha"
    arquivos = {g.stem for g in pasta.glob("*.json")} if pasta.exists() else set()
    fl = saida / "campanha-perfis.json"
    if not fl.exists():
        r.erro("Campanha: falta campanha-perfis.json (a lista de quem tem a aba Campanha)")
        return
    lista = set((_ler(fl, r) or {}).get("perfis") or [])
    if lista - arquivos:
        r.erro(f"Campanha: na lista, mas sem p/campanha/{{id}}.json: {sorted(lista - arquivos)[:5]}")
    if arquivos - lista:
        r.erro(f"Campanha: com p/campanha/{{id}}.json, mas fora da lista: {sorted(arquivos - lista)[:5]}")


LINK_SANCAO = re.compile(r"^https://(portaldatransparencia\.gov\.br|contas\.tcu\.gov\.br|conecta-tcu\.apps\.tcu\.gov\.br|certidoes\.apps\.tcu\.gov\.br)/")
# 11 dígitos soltos ou no formato do CPF. Não conta número de processo no caminho de um link do TCU
# (.../acordao-completo/00741520214.PROC), que vem antes de ".PROC".
CPF_NO_TEXTO = re.compile(r"(?<![\d*])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![\d/]|\.PROC)")


def _textos(d: Any, caminho: str = "") -> Iterator[tuple[str, str]]:
    """(campo, texto) de cada valor do JSON. O campo vai sem os números das listas: empresas[].cnep[].nome."""
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _textos(v, f"{caminho}.{k}" if caminho else str(k))
    elif isinstance(d, list):
        for v in d:
            yield from _textos(v, f"{caminho}[]")
    else:
        yield caminho, str(d)


def _conferir_sancoes(saida: Path, pols: list[dict], r: Resultado) -> None:
    """Punições oficiais (sancoes.py): só decisão oficial com link para quem puniu; empresa ligada só pelo próprio CNPJ;
    parlamentar e empresa existem no site; nenhum CPF inteiro em lugar nenhum do arquivo."""
    f = saida / "sancoes.json"
    if not f.exists():
        r.alerta("Sem as punições oficiais (sancoes.json)")
        return
    texto = f.read_text(encoding="utf-8")
    d = _ler(f, r) or {}
    if CPF_NO_TEXTO.search(texto):
        # Diz em que campo está (sem mostrar o número), para achar a causa sem rodar a coleta de novo
        onde = sorted({c for c, v in _textos(d) if CPF_NO_TEXTO.search(v)}) or ["fora dos campos de texto"]
        r.erro(f"Punições oficiais: há um CPF sem máscara em sancoes.json ({', '.join(onde[:5])})")
    ids = {p["id"] for p in pols}
    hoje = d.get("atualizado_em") or ""

    def regs(rs: list[dict], onde: str) -> None:
        for x in rs:
            if not LINK_SANCAO.match(str(x.get("link") or "")):
                r.erro(f"Punições oficiais: {onde} sem link oficial ({x.get('cad')} {x.get('id')})")
            fim = x.get("fim") or ""
            if bool(x.get("vigente")) != (not fim or fim >= hoje):
                r.erro(f"Punições oficiais: {onde} com situação (em vigor ou não) diferente da data final ({x.get('id')})")

    for e in d.get("empresas") or []:
        c = e.get("cnpj") or ""
        if not (saida / "e" / f"{c}.json").exists():
            r.erro(f"Punições oficiais: empresa {c} sem página no site")
        for x in e.get("registros") or []:
            if x.get("cnpj") != c:
                r.erro(f"Punições oficiais: punição de outro CNPJ ligada à empresa {c} ({x.get('cnpj')})")
        regs(e.get("registros") or [], f"empresa {c}")
        for so in e.get("socios") or []:
            regs(so.get("registros") or [], f"sócio da empresa {c}")
    for p in d.get("politicos") or []:
        if p.get("id") not in ids:
            r.erro(f"Punições oficiais: parlamentar {p.get('id')} fora de politicos.json")
        if p.get("casa") != "camara":
            r.erro(f"Punições oficiais: {p.get('id')} ligado sem CPF da fonte oficial (só deputados federais têm CPF na API)")
        regs(p.get("registros") or [], f"parlamentar {p.get('id')}")


def _conferir_transparencia(saida: Path, r: Resultado) -> None:
    """Nota de transparência (PNTP): nota de 0 a 100 dentro da faixa do nível, nota "conferida" só quando o tribunal
    conferiu, link da fonte em cada ciclo, e cada arquivo de cidade ligado a uma cidade do Quem me representa."""
    from .transparencia import NIVEIS
    pasta = saida / "representantes" / "t"
    if not pasta.exists():
        if (saida / "representantes" / "indice.json").exists():
            r.alerta("Sem a nota de transparência dos portais (representantes/t)")
        return
    idx = _ler(saida / "representantes" / "indice.json", r) or {}
    ues = {m[0] for m in idx.get("municipios") or [] if isinstance(m, list) and len(m) == 3}
    erros = 0

    def orgao(o: dict | None, onde: str) -> None:
        nonlocal erros
        if o is None:
            return
        ind, nivel = o.get("indice"), o.get("nivel")
        faixa = NIVEIS.get(nivel)
        if not isinstance(ind, (int, float)) or not 0 <= ind <= 100:
            r.erro(f"Transparência, {onde}: nota fora de 0 a 100 ({ind!r})")
            erros += 1
        elif faixa is None:
            r.erro(f"Transparência, {onde}: nível desconhecido ({nivel!r})")
            erros += 1
        elif not faixa[0] - 0.5 <= ind <= faixa[1] + 0.5:
            r.erro(f"Transparência, {onde}: nota {ind} fora da faixa do nível {nivel} ({faixa[0]} a {faixa[1]})")
            erros += 1
        if o.get("conferida") != (o.get("fase") in ("validacao", "revisao")):
            r.erro(f"Transparência, {onde}: nota marcada como conferida sem o tribunal ter conferido")
            erros += 1
        if o.get("site") and not str(o["site"]).startswith(("http://", "https://")):
            r.erro(f"Transparência, {onde}: link do portal inválido")
        if re.search(r"[√¬]", str(o.get("nome") or "") + str(nivel or "")):
            r.erro(f"Transparência, {onde}: acento estragado da fonte não foi consertado ({o.get('nome')!r})")

    def ciclos(d: dict, onde: str) -> list[dict]:
        cs = d.get("ciclos") or []
        anos = [c.get("ano") for c in cs]
        if anos != sorted(set(anos), reverse=True):
            r.erro(f"Transparência, {onde}: ciclos repetidos ou fora de ordem ({anos})")
        for c in cs:
            if not str(c.get("arquivo") or "").startswith("https://"):
                r.erro(f"Transparência, {onde} {c.get('ano')}: sem o link do arquivo oficial")
        return cs

    n = 0
    for f in sorted(pasta.glob("*.json")):
        if f.name == "resumo.json":
            continue
        d = _ler(f, r) or {}
        if f.stem not in ues:
            r.erro(f"Transparência: arquivo de cidade que não está no Quem me representa ({f.name})")
        for c in ciclos(d, d.get("nome") or f.stem):
            for t in ("prefeitura", "camara"):
                orgao(c.get(t), f"{d.get('nome')} {c.get('ano')} {t}")
        n += 1
        if erros > 30:
            r.erro("Transparência: erros demais; o resto não foi conferido")
            return
    for f in sorted((pasta / "uf").glob("*.json")):
        d = _ler(f, r) or {}
        for c in ciclos(d, f.stem):
            for o in c.get("orgaos") or []:
                orgao(o, f"{f.stem} {c.get('ano')} {o.get('nome')}")
    res = _ler(pasta / "resumo.json", r) or {}
    for c in res.get("ciclos") or []:
        if c.get("n_sem_cidade", 0) > max(10, 0.02 * (c.get("prefeituras", 0) + c.get("camaras", 0))):
            r.erro(f"Transparência {c.get('ano')}: {c['n_sem_cidade']} prefeituras e câmaras sem cidade no TSE "
                   f"(exemplos: {', '.join(c.get('sem_cidade', [])[:5])})")
        elif c.get("n_sem_cidade"):
            r.alerta(f"Transparência {c.get('ano')}: {c['n_sem_cidade']} órgãos sem cidade no TSE: {', '.join(c.get('sem_cidade', [])[:10])}")
    if ues and n < 0.5 * len(ues) and len(ues) > 100:
        r.erro(f"Transparência: só {n} cidades com nota, de {len(ues)}")


def _conferir_representantes(saida: Path, r: Resultado) -> None:
    """Quem me representa: toda cidade da busca tem arquivo, todo estado tem arquivo, nenhuma Câmara Municipal ou
    Assembleia tem mais eleitos que cadeiras, todo eleito tem nome e partido e nenhum dado pessoal além do que o
    site mostra (a data de nascimento só liga os arquivos do TSE e não pode sair da coleta)."""
    pasta = saida / "representantes"
    if not (pasta / "indice.json").exists():
        r.alerta("Sem a página Quem me representa (representantes/indice.json)")
        return
    idx = _ler(pasta / "indice.json", r) or {}
    muns = idx.get("municipios") or []
    if len(muns) < 2:
        r.erro("Quem me representa: lista de cidades vazia")
    ufs = {m[2] for m in muns if isinstance(m, list) and len(m) == 3}
    for uf in sorted(ufs):
        if not (pasta / "uf" / f"{uf}.json").exists():
            r.erro(f"Quem me representa: falta o arquivo do estado {uf}")
    menos, sem_prefeito, proibido = [], 0, re.compile(r"nasc|cpf|email|titulo", re.I)

    def pessoas(x: Any) -> Iterator[dict]:
        for k in ("prefeito", "vice_prefeito", "governador", "vice_governador", "presidente", "vice_presidente"):
            if isinstance(x.get(k), dict):
                yield x[k]
        for k in ("vereadores", "deputados_estaduais", "deputados_federais", "senadores"):
            yield from (p for p in x.get(k) or [] if isinstance(p, dict))

    def conferir_pessoas(x: dict, onde: str) -> None:
        for p in pessoas(x):
            if not str(p.get("nome") or "").strip() or not str(p.get("partido") or "").strip():
                r.erro(f"Quem me representa, {onde}: eleito sem nome ou sem partido ({p.get('nome')!r})")
            vaz = [k for k in p if proibido.search(k)] + [k for k in (p.get("em_2026") or {}) if proibido.search(k)]
            if vaz:
                r.erro(f"Quem me representa, {onde}: dado pessoal que não deveria sair da coleta ({', '.join(vaz)})")
            pat = p.get("patrimonio")
            if pat is not None and (not isinstance(pat, (int, float)) or pat < 0 or (p.get("sem_bens") and pat != 0)):
                r.erro(f"Quem me representa, {onde}: patrimônio declarado inválido ({p.get('nome')!r}: {pat!r})")

    conferir_pessoas(idx, "presidente")
    for ue, nome, uf in (m for m in muns if isinstance(m, list) and len(m) == 3):
        if ue == "DF":
            continue
        f = pasta / "m" / f"{ue}.json"
        if not NOME_ARQ.match(f.name) or not f.exists():
            r.erro(f"Quem me representa: falta o arquivo da cidade {nome} ({uf})")
            continue
        c = _ler(f, r) or {}
        conferir_pessoas(c, f"{nome} ({uf})")
        n, vagas = len(c.get("vereadores") or []), c.get("vagas_vereadores")
        if vagas is not None and n > vagas:
            r.erro(f"Quem me representa, {nome} ({uf}): {n} vereadores eleitos para {vagas} cadeiras")
        elif vagas is not None and n < vagas:
            menos.append(f"{nome} ({uf})")
        sem_prefeito += not c.get("prefeito")
    for f in sorted((pasta / "uf").glob("*.json")) if (pasta / "uf").exists() else []:
        e = _ler(f, r) or {}
        conferir_pessoas(e, f.stem)
        n, vagas = len(e.get("deputados_estaduais") or []), e.get("vagas_estaduais")
        if vagas is not None and n > vagas:
            r.erro(f"Quem me representa, {f.stem}: {n} deputados estaduais eleitos para {vagas} cadeiras")
        if e.get("senadores") and len(e["senadores"]) != 3:
            r.alerta(f"Quem me representa, {f.stem}: {len(e['senadores'])} senadores em exercício (são 3 por estado)")
    if menos:
        r.alerta(f"Quem me representa: {len(menos)} cidade(s) com menos vereadores eleitos que cadeiras no arquivo do TSE "
                 f"(recontagem ou votos anulados), ex.: {', '.join(menos[:5])}")
    if sem_prefeito:
        r.alerta(f"Quem me representa: {sem_prefeito} cidade(s) sem prefeito eleito no arquivo do TSE")


def _conferir_gabinetes(saida: Path, pols: list[dict], r: Resultado) -> None:
    """A verba de cada estado é a soma da verba dos deputados dele em politicos.json; população e cadeiras positivas;
    fontes com link https."""
    f = saida / "gabinetes.json"
    if not f.exists():
        r.alerta("Sem a comparação justa dos gabinetes (gabinetes.json)")
        return
    d = _ler(f, r) or {}
    for k, u in (d.get("fontes") or {}).items():
        if not str(u).startswith("https://"):
            r.erro(f"Gabinetes: fonte sem link https ({k})")
    for ano, b in (d.get("anos") or {}).items():
        soma = Counter()
        for p in pols:
            if p["casa"] == "camara":
                soma[p["uf"]] += ((p.get("por_ano") or {}).get(ano) or {}).get("verba_gabinete") or 0
        vistos = set()
        for u in b.get("ufs") or []:
            vistos.add(u["uf"])
            if abs((u.get("verba") or 0) - soma[u["uf"]]) > 1:
                r.erro(f"Gabinetes {ano} {u['uf']}: verba do estado ({u.get('verba')}) diferente da soma dos deputados ({soma[u['uf']]:.2f})")
            if u.get("teto") and u["verba"] > u["teto"] + 1:
                r.erro(f"Gabinetes {ano} {u['uf']}: verba gasta maior que o teto")
            if u.get("populacao") is not None and u["populacao"] <= 0:
                r.erro(f"Gabinetes {ano} {u['uf']}: população inválida")
        for uf, v in soma.items():
            if v and uf not in vistos:
                r.erro(f"Gabinetes {ano}: estado {uf} com verba e fora da comparação")


def _conferir_historico(saida: Path, r: Resultado) -> None:
    """Histórico da cota: o total de cada Casa em cada ano é a soma dos parlamentares (h/{id}.json) mais as notas sem
    parlamentar (lideranças), e também a soma dos tipos de despesa; cada ano tem as duas Casas; fontes com link https.
    O resumo de cada estado (historico-uf/{UF}.json; no Minas Nossa, o próprio historico.json, com "uf") passa pela
    mesma conta, só com os anos em que cada parlamentar era do estado."""
    f = saida / "historico.json"
    if not f.exists():
        r.alerta("Sem o histórico da cota desde 2008 (historico.json)")
        return
    d = _ler(f, r) or {}
    soma: dict[tuple[str, str, str], float] = Counter()  # (estado ou "", casa, ano)
    for fp in sorted((saida / "h").glob("*.json")) if (saida / "h").exists() else []:
        p = _ler(fp, r) or {}
        for ano, a in (p.get("anos") or {}).items():
            soma[("", p.get("casa", ""), ano)] += a.get("total") or 0
            soma[(a.get("uf") or "?", p.get("casa", ""), ano)] += a.get("total") or 0
            meses = sum((a.get("por_mes") or {}).values())
            if abs(meses - (a.get("total") or 0)) > 1:
                r.erro(f"Histórico {fp.stem} {ano}: soma dos meses ({meses:.2f}) diferente do total ({a.get('total')})")
    _conferir_um_historico(d, soma, r, f"Histórico da cota de {d['uf']}" if d.get("uf") else "Histórico da cota")
    por_uf: dict[tuple[str, int], float] = Counter()
    for fu in sorted((saida / "historico-uf").glob("*.json")) if (saida / "historico-uf").exists() else []:
        du = _ler(fu, r) or {}
        if du.get("uf") != fu.stem:
            r.erro(f"Histórico {fu.stem}: o arquivo diz ser de {du.get('uf')!r}")
            continue
        _conferir_um_historico(du, soma, r, f"Histórico da cota de {fu.stem}")
        for x in du.get("anos") or []:
            por_uf[(x["casa"], x["ano"])] += x["total"]
    if por_uf and not d.get("uf"):
        # todo parlamentar com estado: a soma dos estados é o total da Casa sem as lideranças
        for x in d.get("anos") or []:
            falta = x["total"] - (x.get("fora_parlamentares") or 0) - por_uf[(x["casa"], x["ano"])]
            if abs(falta) > 1:
                r.alerta(f"Histórico {x['casa']} {x['ano']}: {falta:.2f} reais de parlamentares sem estado (fora dos estados)")


def _conferir_um_historico(d: dict, soma: dict, r: Resultado, nome: str) -> None:
    uf = d.get("uf") or ""
    for k, u in (d.get("fontes") or {}).items():
        if not str(u).startswith("https://"):
            r.erro(f"{nome}: fonte sem link https ({k})")
    casas: dict[int, set] = {}
    for x in d.get("anos") or []:
        casas.setdefault(x["ano"], set()).add(x["casa"])
        esperado = soma[(uf, x["casa"], str(x["ano"]))] + (x.get("fora_parlamentares") or 0)
        if abs(esperado - x["total"]) > 1:
            r.erro(f"{nome} {x['casa']} {x['ano']}: total ({x['total']}) diferente da soma dos parlamentares "
                   f"mais lideranças ({esperado:.2f})")
        cats = sum((x.get("categorias") or {}).values())
        if abs(cats - x["total"]) > 1:
            r.erro(f"{nome} {x['casa']} {x['ano']}: soma dos tipos de despesa ({cats:.2f}) diferente do total")
        if x["total"] < 0:
            # um ano inteiro negativo é a fonte com o sinal trocado (oficial.MOTIVOS["camara_sinal_liquido"])
            r.erro(f"{nome} {x['casa']} {x['ano']}: total negativo ({x['total']}): a fonte mudou o sinal dos valores?")
        if x.get("total_hoje") is not None and x["total"] > 0 and not (0.5 < x["total_hoje"] / x["total"] < 5):
            r.erro(f"{nome} {x['casa']} {x['ano']}: valor corrigido pela inflação fora do razoável")
    for ano, cs in sorted(casas.items()):
        if len(cs) < 2:
            r.alerta(f"{nome}: {ano} só tem {', '.join(sorted(cs))}")


# Formato do arquivo da cota da Câmara (build.formato_cota_camara). Numa coleta normal, quase nenhuma nota fora de
# passagem é negativa e a diferença "sem nota" fica perto de 8% do total (R$ 43,6 milhões em 22/12/2026). Com o sinal
# trocado pela Câmara em 22/12/2026, 75% das notas ficaram negativas e a diferença passou de R$ 800 milhões.
NOTAS_NEGATIVAS_MAX = 0.05
SEM_NOTA_MAX = 0.25
NOTAS_MINIMAS = 1000  # com poucas notas (testes, coleta parcial) a parte negativa não diz nada; a coleta real tem 400 mil


def _conferir_formato_cota(meta: dict, r: Resultado) -> None:
    c = meta.get("cota_camara")
    if not c or (c.get("notas") or 0) < NOTAS_MINIMAS:
        return
    parte = c["negativas_fora_passagem"] / c["notas"]
    if parte > NOTAS_NEGATIVAS_MAX:
        r.erro(f"Cota da Câmara: {c['negativas_fora_passagem']} de {c['notas']} notas fora de passagem com valor negativo "
               f"({parte:.0%}): a fonte mudou o formato dos valores?")
    total = c["valor_notas"] + c["valor_sem_nota"]
    if total > 0 and c["valor_sem_nota"] / total > SEM_NOTA_MAX:
        r.erro(f"Cota da Câmara: a diferença sem nota (R$ {c['valor_sem_nota']:,.2f} em {c['meses_sem_nota']} meses) é "
               f"{c['valor_sem_nota'] / total:.0%} do total: a fonte mudou o formato dos valores?")
    elif total <= 0:
        r.erro(f"Cota da Câmara: total das notas e da diferença sem nota não é positivo (R$ {total:,.2f})")


CHAVES_PROIBIDAS_TSE = {"cpf", "email", "titulo", "titulo_eleitor", "descricao", "ds_bem"}


def _dados_pessoais_tse(x: Any, caminho: str, r: Resultado) -> None:
    """Os arquivos do TSE trazem CPF, e-mail, título de eleitor e a descrição de cada bem (com endereço e placa).
    Nada disso pode chegar ao site: nem a chave, nem um número de 11 dígitos (fora o "sq"), nem um e-mail."""
    if isinstance(x, dict):
        for k, v in x.items():
            if k.lower() in CHAVES_PROIBIDAS_TSE:
                r.erro(f"Dado pessoal do TSE no site: {caminho}.{k}")
            elif k != "sq":  # número sequencial do candidato no TSE (público, tem 11 ou 12 dígitos)
                _dados_pessoais_tse(v, f"{caminho}.{k}", r)
    elif isinstance(x, list):
        for i, v in enumerate(x):
            _dados_pessoais_tse(v, f"{caminho}[{i}]", r)
    elif isinstance(x, str) and (re.fullmatch(r"\d{11}", x.strip()) or re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", x)):
        r.erro(f"Parece CPF ou e-mail no site: {caminho}")


def _conferir_patrimonio(saida: Path, r: Resultado) -> None:
    """Patrimônio declarado (patrimonio.py): total de cada declaração = soma dos tipos; uma declaração principal por
    eleição; o resumo bate com o arquivo de cada parlamentar; nenhum dado pessoal do TSE."""
    f = saida / "patrimonio.json"
    if not f.exists():
        r.alerta("Sem o patrimônio declarado ao TSE (patrimonio.json)")
        return
    d = _ler(f, r) or {}
    for k, u in (d.get("fontes") or {}).items():
        if not str(u).startswith("https://"):
            r.erro(f"Patrimônio: fonte sem link https ({k})")
    for p in d.get("politicos") or []:
        fp = saida / "pat" / f"{p['id']}.json"
        x = _ler(fp, r) if fp.exists() else None
        if not x:
            r.erro(f"Patrimônio {p['id']}: está no resumo, mas falta pat/{p['id']}.json")
            continue
        _dados_pessoais_tse(x, f"pat/{p['id']}", r)
        anos: Counter = Counter()
        for dcl in x.get("declaracoes") or []:
            soma = sum(t["valor"] for t in dcl.get("tipos") or [])
            if abs(soma - dcl["total"]) > 1 or dcl["total"] < 0:
                r.erro(f"Patrimônio {p['id']} {dcl['ano']}: total ({dcl['total']}) diferente da soma dos tipos ({soma:.2f})")
            if not str(dcl.get("fonte", "")).startswith("https://"):
                r.erro(f"Patrimônio {p['id']} {dcl['ano']}: sem link da fonte")
            anos[dcl["ano"]] += bool(dcl.get("principal"))
        if any(n != 1 for n in anos.values()):
            r.erro(f"Patrimônio {p['id']}: eleição sem exatamente uma declaração principal ({dict(anos)})")
        prin = [dcl for dcl in x.get("declaracoes") or [] if dcl.get("principal")]
        if prin and (prin[-1]["ano"], prin[-1]["total"]) != (p["ultimo"]["ano"], p["ultimo"]["total"]):
            r.erro(f"Patrimônio {p['id']}: resumo diferente da última declaração")
    n, sem = d.get("total_politicos") or 0, d.get("sem_registro") or 0
    if n and sem > n * 0.1:
        r.alerta(f"Patrimônio: {sem} de {n} parlamentares sem registro achado no TSE")


def _conferir_financas(saida: Path, r: Resultado) -> None:
    """Partes somam o total (com folga de 0,01% para arredondamentos) e todo sinal tem um nível conhecido."""
    pasta = saida / "financas"
    if not (pasta / "indice.json").exists():
        r.alerta("Sem dados da aba de arrecadação e gastos (financas/indice.json)")
        return
    idx = _ler(pasta / "indice.json", r) or {}

    def igual(a: float, b: float) -> bool:
        return abs((a or 0) - (b or 0)) <= max(1.0, 1e-4 * abs(a or 0))

    for ano in idx.get("anos", []):
        d = _ler(pasta / f"{ano}.json", r) or {}
        if not d:
            continue
        if not (d.get("rreo") or {}).get("receitas"):
            r.erro(f"Finanças {ano}: sem receitas do Tesouro (RREO)")
        ex = d.get("executivo")
        if ex and not igual(ex["total"], sum(c["realizado"] for c in ex.get("categorias") or [])):
            r.erro(f"Finanças {ano}: gasto do Executivo diferente da soma das categorias")
        fu = d.get("funcoes")
        if fu and not fu.get("confere"):
            r.alerta(f"Finanças {ano}: a soma das funções de governo não bate com o total do Tesouro")
        a = d.get("arrecadacao")
        if a:
            if not igual(a["total"], sum(g["valor"] for g in a.get("grupos") or [])):
                r.erro(f"Finanças {ano}: arrecadação diferente da soma por grupo de imposto")
            if a.get("por_uf") and not igual(a["total"], sum(u[1] if isinstance(u, list) else u["valor"] for u in a["por_uf"])):
                r.erro(f"Finanças {ano}: arrecadação diferente da soma por estado")
        pe = d.get("pessoal_executivo")
        if pe and pe["pessoas"] != sum(g["pessoas"] for g in pe.get("grupos") or []):
            r.erro(f"Finanças {ano}: servidores do Executivo diferente da soma dos grupos")
        for k in d.get("kpis") or []:
            if k.get("nivel") not in ("verde", "amarelo", "vermelho", "sem_dados"):
                r.erro(f"Finanças {ano}: sinal {k.get('id')} com nível desconhecido")
            if k.get("nivel") != "sem_dados" and not isinstance(k.get("valor"), (int, float)):
                r.erro(f"Finanças {ano}: sinal {k.get('id')} sem valor")


def _comparar_anterior(meta: dict, ant: dict, r: Resultado, ignorar: bool) -> None:
    """Uma queda grande de um dia para o outro quase sempre é falha de coleta, não mudança real."""
    msgs = []
    for ano, v in (ant.get("total_por_ano") or {}).items():
        novo = (meta.get("total_por_ano") or {}).get(ano)
        if novo is not None and v > 0 and novo < v * (1 - QUEDA_MAXIMA):
            msgs.append(f"total da cota de {ano} caiu de R$ {v:,.2f} para R$ {novo:,.2f}")
    for k in ("politicos", "votacoes", "despesas"):
        v, novo = (ant.get("contagens") or {}).get(k), (meta.get("contagens") or {}).get(k)
        if v and novo is not None and novo < v * (1 - QUEDA_MAXIMA):
            msgs.append(f"número de {k} caiu de {v} para {novo}")
    for m in msgs:
        (r.alerta if ignorar else r.erro)(f"Queda em relação à versão publicada: {m}")


def _baixar_anterior(url: str) -> dict | None:
    if not url:
        return None
    try:
        if re.match(r"^https?://", url):
            import requests
            resp = requests.get(url, timeout=30)
            return resp.json() if resp.ok else None
        return json.loads(Path(url).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - sem a versão anterior, só não comparamos
        return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("saida", type=Path)
    ap.add_argument("--anterior", default="", help="meta.json publicado antes (URL ou arquivo)")
    ap.add_argument("--ignorar-queda", action="store_true", help="queda grande vira alerta, não erro")
    a = ap.parse_args(argv)
    ant = _baixar_anterior(a.anterior)
    r = validar(a.saida, anterior=ant, ignorar_queda=a.ignorar_queda)
    print("## Conferência dos dados\n")
    if a.anterior and ant is None:
        r.alerta("Não foi possível ler a versão publicada antes; a comparação de quedas ficou de fora")
    print(f"- {len(r.erros)} erros, {len(r.alertas)} alertas\n")
    for e in r.erros[:60]:
        print(f"- ERRO: {e}")
    for e in r.erros[:8]:  # o motivo também vai para o painel de status (/status/)
        anotar("error", "Conferência dos dados", e)
    for x in r.alertas[:60]:
        print(f"- alerta: {x}")
    return 0 if r.ok else 1


if __name__ == "__main__":
    sys.exit(main())
