"""Confere os limites de tempo do job "coletar" de dados-e-site.yml.

Até 03/12/2026 o job tinha 120 minutos, menos que a soma das etapas (coleta do Brasil de 77 a 101 min, Minas Nossa
de 30 a 57 min): o GitHub cancelava o job inteiro, nada era publicado e o cache da coleta não era salvo, então a
coleta seguinte relia tudo do mesmo ponto e demorava o mesmo tanto. Estes testes travam a conta quando alguém muda um
limite. Lê o YAML com expressões simples (o coletor não depende de PyYAML).
"""
import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "dados-e-site.yml"
# Etapas sem limite próprio (instalar Python e Node, montar MG, Eleição, Terras Raras, Análises, enviar o site,
# resumos): somadas, levaram menos de 10 min nas execuções de 11/2026. Folga de 30.
FOLGA_ETAPAS_SEM_LIMITE = 30


def _job_coletar() -> str:
    texto = WORKFLOW.read_text(encoding="utf-8")
    inicio = texto.index("\n  coletar:\n")
    fim = re.search(r"\n  [a-z_-]+:\n", texto[inicio + 1:])
    return texto[inicio: inicio + 1 + fim.start()] if fim else texto[inicio:]


def _etapas(job: str) -> list[str]:
    return re.split(r"\n      - ", job.split("\n    steps:\n", 1)[1])


def _limite(trecho: str) -> int | None:
    m = re.search(r"^\s+timeout-minutes:\s*(\d+)", trecho, re.M)
    return int(m.group(1)) if m else None


def test_limite_do_job_cabe_a_soma_das_etapas():
    job = _job_coletar()
    limite_job = _limite(job.split("\n    steps:\n", 1)[0])
    soma = sum(_limite(e) or 0 for e in _etapas(job))
    assert limite_job is not None
    assert soma + FOLGA_ETAPAS_SEM_LIMITE <= limite_job, (soma, limite_job)
    assert limite_job <= 360, "o GitHub não deixa um job passar de 6 horas"


def test_coleta_e_mg_tem_limite_proprio():
    etapas = _etapas(_job_coletar())
    for nome in ("Coletar dados oficiais", "Minas Nossa: montar os dados de MG", "Verificação independente"):
        etapa = next(e for e in etapas if nome in e.split("\n", 1)[0])
        assert _limite(etapa), f"a etapa '{nome}' precisa de timeout-minutes"


def test_cache_da_coleta_e_salvo_antes_de_minas_nossa():
    etapas = [e.split("\n", 1)[0] for e in _etapas(_job_coletar())]
    pos = lambda nome: next(i for i, e in enumerate(etapas) if nome in e)  # noqa: E731
    assert pos("Coletar dados oficiais") < pos("Guardar o cache da coleta") < pos("Minas Nossa: montar os dados de MG")
    assert pos("Minas Nossa: montar os dados de MG") < pos("Minas Nossa: guardar o cache")
