"""Relógio dos testes: todo teste (e os geradores de dados dos testes de navegador) roda como se fosse o dia em que os
dados fictícios foram escritos.

Os governos simulados (FakeGov, FakeEstado, FakeTSE) têm dados de 2025 e 2026. Sem relógio fixo, a coleta decide pelo
dia de verdade quais anos ainda mudam e quais anos mostrar, e os testes quebram a cada virada de ano: em 01/01/2027
2025 virou ano fechado (a cópia da cota da Câmara não é mais baixada de novo) e o Minas Nossa passou a mostrar só
2026 e 2027. Com o relógio fixo, o resultado não depende do dia em que o teste roda.

Só a data muda (`date.today()`, `datetime.now()`): `time.time()` continua o de verdade, porque os arquivos do cache
são gravados com a hora de verdade e a coleta mede a idade de cada cópia por ela (`util.download`).

Teste que precisa de outro dia passa `hoje=` à função, ou usa `time_machine.travel` dentro do teste.
"""
import datetime as dt
import time

import time_machine
from time_machine import escape_hatch

# Último dia em que os testes passaram com o relógio de verdade (meio-dia em Brasília, longe da virada do dia em UTC).
DIA_DOS_DADOS = dt.datetime(2026, 12, 30, 15, 0, tzinfo=dt.timezone.utc)


def parar() -> time_machine.travel:
    """Põe o relógio de Python no DIA_DOS_DADOS (o tempo continua andando a partir dali)."""
    viagem = time_machine.travel(DIA_DOS_DADOS, tick=True)
    viagem.start()
    time.time = escape_hatch.time.time
    time.time_ns = escape_hatch.time.time_ns
    return viagem
