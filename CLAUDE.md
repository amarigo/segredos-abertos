# Segredos Abertos: guia do projeto

Portal de transparência sobre o dinheiro público no Brasil: gastos da cota parlamentar, votações, emendas
parlamentares, arrecadação e gastos da União, incentivos a empresas e projetos em andamento (tramitação).
Sites irmãos no mesmo repositório: Minas Nossa (`/mg/`), Eleição 2026 (`/eleicao2026/`), Terras Raras em Minas
(`/terras-raras/`), painel de análises (`/analises/`) e painel de status (`/status/`).
Publicado em https://amarigo.github.io/segredos-abertos/. Visão geral em [README.md](README.md).

## Fontes de dados: API primeiro

Para toda fonte de dados, verifique sempre se existe uma API oficial antes de
qualquer outra forma de coleta. A API é sempre a primeira opção.

Ordem de preferência:
1. API oficial (ex.: API da Câmara `dadosabertos.camara.leg.br/api/v2`, API do
   Senado `legis.senado.leg.br/dadosabertos`, API do Portal da Transparência
   `api.portaldatransparencia.gov.br`, API do Transferegov).
2. Arquivos oficiais de dados abertos para download (CSV/ZIP), quando a API
   não existe, não traz o dado ou é lenta demais para o volume.
3. Ler páginas HTML, só quando não há nenhuma das opções acima.

Ao usar a opção 2 ou 3, deixe escrito no código por que a API não serviu.

## Tecnologia

- Coleta (ETL): Python 3.12 (`etl/sa_etl`, `mg/etl/mg_etl`, `eleicao2026/etl/el_etl`). Dependências fixas em
  `etl/requirements.txt` (`requests`, `numpy`, `pypdf` para ler o texto dos pareceres). Não há backend nem servidor: o resultado da coleta são arquivos JSON.
- Site e app: React 18 + TypeScript + Vite + Mantine 8 (`site/`), instalável no celular como PWA. O Minas Nossa é o mesmo site,
  montado com `--mode mg`. Eleição 2026 (`eleicao2026/site/`), Terras Raras (`terras-raras/gerar_pagina.py`) e o
  painel de status (`status/`) são páginas próprias, sem React.
- Dados: arquivos JSON gerados em `site/public/data/` e `site/public-mg/data/` (fora do git). Downloads e consultas
  de CNPJ ficam em `etl/.cache/`, guardado entre execuções pelo cache do GitHub Actions. Dados escritos à mão ficam
  em `terras-raras/dados/*.csv` e `site/src/corrupcao/dados.ts`, cada item com link da fonte.
- Hospedagem e publicação: GitHub Pages, publicado pelo workflow
  [`dados-e-site.yml`](.github/workflows/dados-e-site.yml) (job `publicar`).

## Atualização

- Todo dia às **2h de Brasília** (`cron: "0 5 * * *"`, UTC) o workflow "Dados e site" roda os testes, coleta,
  confere, verifica com a segunda fonte, monta todos os sites e publica. Também roda a cada push no `main`. O GitHub
  atrasa agendamentos (em 11/2026, de 7 a 10 horas): [`tentar-de-novo.yml`](.github/workflows/tentar-de-novo.yml) olha
  a cada 30 minutos e, se a coleta do dia não começou depois das 2h, dispara na hora.
- Se a coleta, a conferência ou a verificação do Brasil falhar, os outros sites são publicados assim mesmo e os dados
  do Brasil ficam os que já estavam no ar (conferidos), tirados da última cópia publicada
  (`.github/scripts/ultima-copia-publicada.sh`); o painel de status mostra o erro e uma nova coleta é disparada.
- Terras Raras não espera a coleta: [`terras-raras.yml`](.github/workflows/terras-raras.yml) publica só essa página a
  cada push que mexa em `terras-raras/` (e "Dados e site" não roda para esses pushes). Tem fila própria, para não
  cancelar a coleta que espera na fila, e roda de novo depois de cada "Dados e site" (com sucesso ou falha), para pôr no ar a
  página do main caso a coleta tenha montado uma mais velha.
- Se uma fonte oficial falhar, a coleta usa a última cópia boa, mostra aviso com a data dela, guarda o motivo
  (`meta.json`, `motivos_falha`) e `tentar-de-novo.yml` tenta de novo (no máximo uma coleta a cada 2 horas) até tudo
  responder. Mais de 3 falhas seguidas da mesma fonte (`etl/falhas_seguidas.py`): a coleta abre um aviso no GitHub,
  "Fonte com falhas seguidas: ...", pedindo um caminho alternativo oficial (`etl/avisar_fontes.py`); fecha sozinho
  quando a fonte volta.
- Para atualizar na hora: Actions > Dados e site > Run workflow (branch `main`). Opções `ignorar_queda` e
  `ignorar_barreira` só quando a queda ou a diferença for real e entendida.

## Fontes de dados

Todas as áreas abaixo são coletadas todo dia, na execução das 2h (os dados de origem mudam no ritmo de cada fonte).

| Área | Fonte (API primeiro) | Coletor |
|---|---|---|
| Gastos: cota dos deputados (CEAP) | API da Câmara (`/deputados`); notas pelo arquivo anual `camara.leg.br/cotas/Ano-{ano}.csv.zip` (volume); passagens e página oficial do deputado para completar | `etl/sa_etl/camara.py`, `passagens.py`, `recursos.py` |
| Gastos: cota dos senadores (CEAPS) | API administrativa do Senado (`adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/despesas_ceaps/{ano}`) | `etl/sa_etl/senado.py` |
| Gastos: servidores do Executivo, da Câmara e do Senado | Portal da Transparência, arquivo mensal do SIAPE (a API só consulta servidor por servidor); arquivo de funcionários da Câmara; API de servidores do Senado | `etl/sa_etl/fin_pessoal.py` |
| Gasto com assessores: comparação justa entre estados | API SIDRA do IBGE (população, tabela 6579; rendimento do trabalho principal da PNAD Contínua, tabela 5436; a outra API do IBGE, `servicodados`, recusa o GitHub Actions); verba e teto de cada deputado pela página oficial (`recursos.py`); secretários de hoje pelo arquivo de funcionários da Câmara; teto mensal, faixa de salário e cota por estado pela página "Gastos parlamentares" da Câmara (sem API); equipe dos senadores pela API administrativa do Senado | `etl/sa_etl/gabinetes.py` |
| Histórico da cota desde 2008 (somas por ano, Câmara e Senado) | Arquivos anuais da cota da Câmara (`camara.leg.br/cotas/Ano-{ano}.csv.zip`; a API `/deputados/{id}/despesas` dá um deputado por vez) e API CEAPS do Senado, de 2008 até hoje; nos anos da coleta principal, o número do perfil (com as passagens que faltam no arquivo desde 08/2025); IPCA pela API SIDRA; estado de cada senador pela API do Senado (`/senador/lista/legislatura/{n}`), porque a API CEAPS não traz. Só as somas ficam no cache (`historico/`); ano fechado é somado de novo a cada 30 dias. Grava também a bancada de cada estado (`historico-uf/{UF}.json`), que o Minas Nossa usa | `etl/sa_etl/historico.py` |
| Patrimônio declarado (deputados, senadores e todos os eleitos do Quem me representa) | Dados abertos do TSE: a API do portal (CKAN, `package_show` e `package_search`) diz onde está cada arquivo; os dados só existem como CSV em ZIP no CDN do TSE (o portal não liga a consulta de dados, e a API do DivulgaCandContas recusa acesso automático, HTTP 403). Lemos só nome, cargo, resultado, partido, nascimento, tipo e valor do bem: nada de CPF, e-mail, título de eleitor ou descrição do bem (`validar.py` bloqueia). Parlamentar ligado ao TSE pelo nome civil e nascimento (arquivo de deputados da Câmara, API `/senador/{codigo}` do Senado). No Quem me representa, cada eleito (prefeito, vereador, governador, deputado estadual, presidente e vices) leva a soma dos bens declarados na candidatura, pelo mesmo arquivo e pelo número do candidato no TSE. Cache de 30 dias (`tse/`), o mesmo para as duas páginas | `etl/sa_etl/tse.py`, `patrimonio.py`, `representantes.py` |
| Empresas e donos | Base CNPJ da Receita Federal, via Minha Receita | `etl/sa_etl/cnpj.py` |
| Quem me representa (todos os eleitos de cada cidade, com o patrimônio declarado) | Arquivos de candidatos, de bens e de vagas do TSE de 2022, 2024 e 2026, achados pela API CKAN de dados abertos do TSE (o DivulgaCandContas recusa robôs; o site de resultados só dá uma cidade por pedido); quem deixou o cargo para disputar 2026 pelo nome e nascimento (CF, art. 14, § 6º; o nascimento não sai da coleta); eleições suplementares de prefeito e de vereador e o aviso do TSE para eleição anulada pelo site de resultados do TSE (`comum/config/ele-c.json` e o JSON de cada cidade; os dados abertos não têm as suplementares); federais e senadores de hoje pela lista já coletada da Câmara e do Senado. Leitura guardada 7 dias (2022: 30). Conferido com as vagas e, por sorteio, com o site de resultados do TSE (`verificar.py`) | `etl/sa_etl/representantes.py` |
| Votações | Câmara: arquivos de votações em CSV, conferidos com a API (`/votacoes/{id}/votos`); Senado: API `/votacao` | `etl/sa_etl/camara.py`, `senado.py`, `temas.py`, `ideologia.py` |
| Emendas | Portal da Transparência, arquivo completo de emendas (ZIP); pagamentos pelos arquivos diários de despesas | `etl/sa_etl/emendas.py`, `pagamentos.py` |
| Emendas Pix: em que a prefeitura gastou e a quem pagou | API do Transferegov, Transferências Especiais (`api-publica.transferegov.gestao.gov.br/especiais`): plano de ação, executor, metas e pagamentos do relatório de gestão; leitura aos poucos (15 min por execução), cada tabela vale 7 dias | `etl/sa_etl/transferegov.py` |
| Arrecadação e gastos da União | API do Siconfi (Tesouro): RREO anexos 1 e 2 (dívida desde 2018, bimestre a bimestre, em `fin_divida.py`), RGF anexo 1; pessoas do Executivo pela API do Portal (`servidores/por-orgao`); Receita Federal, CSV de arrecadação (sem API); Portal da Transparência, orçamento da despesa (arquivo anual); IPCA pela API do SIDRA/IBGE | `etl/sa_etl/fin_tesouro.py`, `fin_receita.py`, `fin_orcamento.py`, `financas.py` |
| Incentivos | Renúncia fiscal pelos arquivos anuais do Portal (a API `renuncias-valor` tem as mesmas linhas, mas sem filtro de ano leva 8 horas; fica de reserva e avisa se tiver ano novo; chave no secret `PORTAL_TRANSPARENCIA_CHAVE`); pagamentos a empresas pela API do Portal (`despesas/recursos-recebidos`, todo favorecido, mês a mês, lida pelo workflow semanal [`pagamentos-empresas.yml`](.github/workflows/pagamentos-empresas.yml), domingo às 2h de Brasília), arquivos diários como reserva (recusados para robôs desde 29/10/2026) | `etl/sa_etl/incentivos.py`, `renuncias.py`, `recursos_recebidos.py` |
| Tramitação | API da Câmara (`/eventos`, `/eventos/{id}/pauta`, `/proposicoes`, `/proposicoes/{id}/relacionadas`) e API do Senado (`/plenario/agenda`, `/comissao/agenda`, `/processo`, `/processo/{id}`); argumentos a favor e contra copiados do PDF oficial da justificação, do parecer e do voto em separado (a API não traz o texto); na pauta, sem documento oficial contra, quem fala contra em notícias (API do GDELT, depois RSS de busca do Google e do Bing Notícias; frase copiada da página da notícia, com veículo, data e link, marcada como fonte não oficial) | `etl/sa_etl/tramitacao.py`, `debate.py`, `noticias.py` |
| Dia a dia (presença e gastos de cada data) | Câmara: arquivos anuais de eventos dos dados abertos (`eventos`, `eventosPresencaDeputados`, `eventosOrgaos`), a mesma publicação da API `/eventos/{id}/deputados`, que só traz um evento por vez (a consulta por deputado lista eventos sem presença); conferidos todo dia com a API. Senado: votações nominais da API `/votacao`. Cidade do fornecedor pelo CNPJ (Receita). Pontos para conferir: presença em Brasília e refeição de restaurante de outro estado na mesma data (só Câmara) | `etl/sa_etl/agenda.py` |
| Punições e condenações oficiais | API do Portal da Transparência (`/ceis`, `/cnep`, `/ceaf`, 15 linhas por página, leitura aos poucos: 8 min por execução, a lista vale 3 dias; chave no secret `PORTAL_TRANSPARENCIA_CHAVE`); listas do TCU pela API da Plataforma de Certidões (`certidoes.apps.tcu.gov.br/api/publico`: contas irregulares, fins eleitorais, inabilitados, inidôneos); CPF dos deputados pela API da Câmara (`/deputados/{id}`). Empresa pelo CNPJ, sócio pelo nome e meio do CPF, deputado pelo CPF; senadores ficam de fora (o Senado não publica CPF) | `etl/sa_etl/sancoes.py` |
| Nota de transparência dos portais (prefeitura e câmara de cada cidade, órgãos de cada estado) | Programa Nacional de Transparência Pública (PNTP, Atricon e Tribunais de Contas), sem API de dados: a API do WordPress do site (`pntp.atricon.org.br/wp-json/wp/v2/media`) diz onde está o ZIP de cada ciclo (a página de dados abertos recusa robôs, Cloudflare); do ZIP (até 288 MB) só a planilha de notas é lida, em pedaços (Range), e só de novo quando o ETag muda. Acento da fonte consertado; cidade ligada pelo nome e UF à lista do Quem me representa (sem código IBGE na planilha). Nota só da autoavaliação marcada como não conferida | `etl/sa_etl/transparencia.py` |
| Julgamentos do STF (voto de cada ministro) | Sem API pública: serviços JSON do próprio portal do STF (`pauta/services/calendario-service.asp`, `lista-service.asp`, `sistemas.stf.jus.br/repgeral/votacao`), só Plenário Virtual; leitura aos poucos (10 min por execução), sessão encerrada há 20 dias fica guardada. O que está em julgamento: primeira frase do relatório do relator (PDF em `digital.stf.jus.br`, link no mesmo serviço de votação), copiada sem mudar palavras, com a explicação em palavras simples ao lado; só em ADI, ADC, ADO, ADPF e ACO (em RE e ação rescisória o relatório pode citar pessoas comuns); cada relatório é lido uma vez (4 min por execução). TSE ainda fora: o site recusa acesso automático (Akamai, HTTP 403) e a busca de jurisprudência exige captcha | `etl/sa_etl/tribunais.py` |
| Dinheiro da campanha (doadores e fornecedores, ligados ao mandato) | Sem API linha a linha: arquivo "Prestação de contas de candidatos" do TSE (2018, 2022, 2026; endereço pela API CKAN `dadosabertos.tse.jus.br/api/3`, arquivo no CDN `cdn.tse.jus.br`; a API do DivulgaCandContas recusa robôs); só baixa de novo quando o ETag muda (ano recente a cada coleta, anteriores a cada 30 dias). CPF e nome civil pela API da Câmara (`/deputados/{id}`) e do Senado (`/senador/{codigo}`): o CPF só acha a candidatura e vira hash. Ligações: mesmo CNPJ (fornecedor da campanha e da cota ou emenda) e nome completo + 6 dígitos do CPF (doador e sócio; parlamentar e sócio) | `etl/sa_etl/campanha.py` |
| Fotos dos políticos | Deputados federais: API da Câmara (`urlFoto`); senadores: API do Senado (`UrlFotoParlamentar`); deputados estaduais: endereço da foto da página oficial da ALMG, conferido na coleta (a API da ALMG não traz foto); governador e vice: ZIP de fotos dos candidatos do TSE (só as dos eleitos vão para o site). Sem foto, o site mostra as iniciais; o perfil dá o crédito da fonte (`site/src/components/Foto.tsx`) | `camara.py`, `senado.py`, `mg/etl/mg_etl/almg.py`, `governo.py` |
| Shows e cultura em MG | Contratação de artistas: API de consultas do PNCP (inexigibilidade, art. 74, II da Lei 14.133, e o resultado de cada item), leitura aos poucos (8 min por execução, com a mesma pausa entre pedidos das licitações, por causa do HTTP 429); emendas Pix com show ou evento: arquivos do Transferegov que o coletor nacional já grava; Lei Rouanet: API do SALIC (`/incentivadores` e `/projetos`, UF=MG; divisão por ano pelo recibo de cada doação, `/incentivadores/{id}/doacoes`, lida aos poucos dos maiores doadores para os menores, 5 min por execução, separados dos 4 min das listas, e só lida de novo quando o total do doador muda); população e regiões: APIs do IBGE (agregado 6579 e localidades) | `mg/etl/mg_etl/cultura.py` |
| Minas Gerais | ALMG (API e dados abertos), TSE, Dados MG (viagens do governo pelo SCDP), Siconfi, Portal da Transparência; mapa das cidades visitadas pela API de malhas do IBGE (`mapa_mg.py`) | `mg/etl/mg_etl/` (veja `mg/README.md`) |
| Licitações e contratações diretas (governo de MG e cada cidade) | API de consulta do PNCP (`pncp.gov.br/api/consulta/v1`: `/contratacoes/publicacao` por UF, município e modalidade; `/contratos` por órgão); a API limita os pedidos (HTTP 429): leitura aos poucos (18 min por execução); cidades ano a ano (o ano atual vale 1 dia), estado só no ano atual, mês a mês (mês atual vale 3 dias, os outros 30) | `mg/etl/mg_etl/pncp.py` |
| Eleição 2026 | Resultados e boletins de urna do TSE | `eleicao2026/etl/el_etl/` (veja `eleicao2026/README.md`) |
| Eleitos de 2026 (mandato 2027) | Resultado da eleição estadual no site de resultados do TSE (JSON oficial); conferido com os arquivos de candidatos e de vagas (dados abertos do TSE, via API CKAN); API da Câmara e do Senado para quem já tem mandato. Baixado pelo workflow [`eleitos-2026.yml`](.github/workflows/eleitos-2026.yml) todo dia às 2h de Brasília, junto com a coleta (e à mão); grava só quando algo mudou | `eleicao2026/etl/el_etl/eleitos.py` |
| Terras Raras | Sem API que junte os dados: planilhas à mão em `terras-raras/dados/`, cada linha com fonte e data. Painel econômico com a estimativa do que o Brasil deixa de ganhar por não separar os óxidos aqui (estudos de viabilidade das empresas e dólar PTAX da API do Banco Central). História em capítulos, mapa por indicador, rota do minério (`fluxos.csv`, mapa-múndi do Natural Earth em `geo/mundo.json`), simulador da perda, dicionário de indicadores (`indicadores.csv`) e frescor de cada planilha. Notícias com fonte nacional e estrangeira marcadas. Conferidas por `terras-raras/conferir.py` e publicadas sozinhas pelo workflow [`terras-raras.yml`](.github/workflows/terras-raras.yml) a cada push que mexa na pasta (troca só a página na última cópia publicada do site) | `terras-raras/gerar_pagina.py` (veja `terras-raras/COMO_ATUALIZAR.md`) |

O ponto de entrada da coleta nacional é `etl/sa_etl/build.py`. A tabela completa com links está no README.

## Regras de ouro

1. **Precisão dos dados primeiro.** Nunca publique um número que não foi conferido com a fonte oficial. Sempre dados
   reais, coerentes e com link para o original.
2. **Não causar dano a terceiros.** Não publique dado pessoal além do que a fonte oficial já torna público (CPF sempre
   mascarado; `validar.py` bloqueia CPF à mostra). Nunca exponha segredos: chaves ficam em variáveis de ambiente ou
   secrets do GitHub, nunca no repositório nem no chat.
3. Todo número mostrado numa página mostra a fonte e a data da última atualização.
4. Não escreva valores fixos no código; eles vêm dos arquivos de dados.

## Convenções

- Idioma: o site está em português (padrão), com inglês e espanhol traduzidos no navegador por
  `site/public/i18n/tradutor.js`, com dicionários em `site/public/i18n/en.json` e `es.json` (Eleição 2026:
  `eleicao2026/site/i18n/`). Dados oficiais (nomes, partidos, categorias) não são traduzidos. Código, comentários,
  commits e documentação do repositório são escritos em português, em linguagem simples.
- Menus, em todos os sites: poucas seções no topo, cada uma com uma pergunta clara (Políticos, Votações, Dinheiro,
  Investigar, Como funciona), definidas em `site/src/menu.ts`. As páginas de cada seção aparecem como abas só quando a
  pessoa entra nela. Página nova entra numa seção existente, não como seção nova. Todas as abas sempre à vista: se não
  couberem numa linha, quebram para a de baixo; nunca rolam de lado nem ficam cortadas. Conferido por `site/e2e/menu.ts`.
- Visual: o da Eleição 2026, igual em todos os sites (padrão de site público brasileiro, gov.br): faixa azul-escura no
  topo com fio verde e amarelo, azul gov.br nos links e botões, botões e menus em pílula, letra Raleway com números
  alinhados, título da página com o fio verde e amarelo. No site React, design system [Mantine](https://mantine.dev)
  (`@mantine/core`) com esse visual só no tema (`site/src/tema.ts`: cores, letra e cantos): use os componentes e as
  propriedades deles (`Card`, `Paper`, `Tabs`, `Accordion`, `Title`, `Text c="dimmed"`...) em vez de CSS próprio.
  Casca do site (topo, menu, abas da seção, rodapé) em `site/src/components/Casca.tsx`. Terras Raras usa as mesmas
  cores em `terras-raras/pagina_modelo.html`; a referência é o bloco "Visual do Segredos Abertos" de
  `eleicao2026/site/corpo.html`.
- Menos carga para quem lê (https://lawsofux.com/articles/2015/design-principles-for-reducing-cognitive-load/): uma
  ideia principal por tela, o resto recolhido (`Accordion`) a um clique; linguagem simples; o mesmo padrão em todas as
  páginas. Simplificar é reorganizar: nenhum dado, fonte ou data some do site.
- Componentes comuns do site em `site/src/components/` (`ui.tsx`: `Barras`, `GastoMensal`, `Espectro`, `VotoBarra`,
  `LinkNota`, `Explain`...; `Selo.tsx`: selo da verificação). Reaproveite (ou use o do Mantine) antes de criar um
  componente só para uma página.
- Migração em andamento: páginas antigas ainda usam `site/src/styles.css`, cujas cores e letra já apontam para as
  variáveis do Mantine (`--mantine-*`). Ao mexer numa página, troque o HTML com classes próprias pelos componentes do
  Mantine e apague o CSS que ficar sem uso. Ficam fora do Mantine só as cores que ele não tem: a paleta validada das
  séries dos gráficos (`--s1`...`--c8`), as cores de voto (`--sim`, `--nao`) e o mapa. Os gráficos do site são
  componentes próprios em SVG (`ui.tsx`, `graficos.tsx`); o painel de análises usa Apache ECharts
  (`analises/painel.html`, ajudantes `barras`, `linhas`, `rosca`, `desenhar`). Para mudar o painel, siga a skill
  `.claude/skills/painel-analises/`.
- Skills do agente (`.claude/skills/`): toda skill passa pelo SkillSpector da NVIDIA antes de entrar e a cada push
  (workflow [`skills-seguranca.yml`](.github/workflows/skills-seguranca.yml)). Como instalar uma skill nova e os achados
  aceitos em [`.claude/skillspector/README.md`](.claude/skillspector/README.md). Fichas de visual de marcas, só para
  consulta, em `.claude/referencias/design-md/`.

## Comandos

- Coletar dados localmente (precisa de internet):
  `cd etl && pip install -r requirements.txt -r requirements-dev.txt && python -m sa_etl.build --saida ../site/public/data --cache .cache --anos 2025 2026`
- Rodar o site: `cd site && npm install && npm run dev` (Minas Nossa: `npm run build:mg && npm run preview:mg`)
- Testes do coletor: `python -m pytest -q etl/tests` (também `mg/etl/tests`, `eleicao2026/etl/tests`, `analises/tests`,
  `terras-raras/tests`)
- Testes do site: `cd site && npm test`; no navegador: `npm run test:e2e` (e `test:e2e:mg`, `test:e2e:eleicao`),
  depois de gerar dados fictícios com `python etl/tests/gerar_dados_teste.py site/public/data`
- Conferência dos dados (bloqueia a publicação se algo não bater):
  `cd etl && python -m sa_etl.validar ../site/public/data`
- Verificação com a segunda fonte oficial: `cd etl && python -m sa_etl.verificar ../site/public/data --cache .cache`
- Painel de status: não precisa de comando. `status/index.html` e `status/painel.js` leem tudo na hora pela API do
  GitHub Actions e pelos arquivos publicados. Testes das contas: `node --test status/painel.test.mjs`. O motivo de cada
  problema chega como anotação do Actions, escrita por `etl/anotar.py`.
- Painel de análises: `python analises/publicar.py --nacional site/public/data --mg site/public-mg/data --eleicao eleicao2026/dados/tse --terras terras-raras/dados --saida /tmp/analises`

## Conferência

- Estratégia de testes, riscos e engenharia de caos em [TESTES.md](TESTES.md). Cada risco tem testes e uma trava em
  produção; cada fonte tem testes contra o governo simulado (`etl/tests/fakegov*.py`).
- `etl/sa_etl/validar.py` confere somas, votos repetidos, CPFs, links e quedas maiores que 20%; se falhar, o site no
  ar continua com a versão anterior.
- `etl/sa_etl/verificar.py` sorteia números do site e confere cada um numa segunda fonte oficial. Mais de 2% de
  diferenças sem motivo numa seção (com 20 ou mais conferidos) barra a publicação.
- Média da Casa ao lado de cada número do perfil: `etl/sa_etl/medias.py` (`meta.json`, `medias_casa`). Dinheiro e
  equipe: média de quem ficou o período inteiro (nota da cota em todos os meses, com folga de um mês); quem ficou menos é
  comparado com a média proporcional aos meses. Taxas: média de todos que têm a taxa. `validar.py` refaz a conta.
- Avisos de erro e direito de resposta chegam como issues no GitHub (formulários em `.github/ISSUE_TEMPLATE/`, link
  no fim de cada página, `site/src/components/Confianca.tsx`). Cada aviso é conferido com a fonte oficial; se o site
  estiver errado, corrija com teste e registre o motivo como abaixo, e responda no próprio aviso com o que mudou.
- Diferenças com motivo entendido ficam registradas em `etl/sa_etl/oficial.py` (`MOTIVOS`), e não são investigadas de
  novo do zero. Diferenças sem motivo vão para o relatório de conferência manual `revisao-manual.md` e
  `revisao-manual.csv`, publicados junto dos dados (`data/`), onde a conclusão é anotada.

## Trabalho em threads

- Uma thread por funcionalidade; a cada etapa concluída, comece uma nova com uma passagem curta (o que foi feito, o
  que está aberto, arquivos tocados).
- Trabalho mecânico (tradução, atualizações de versão, testes, pequenos ajustes de tela) → Sonnet. Lógica de dados e
  arquitetura → Opus.
- O coordenador delega; não implementa.

## Skills do agente

### Onde ficam as tarefas

Nas issues do GitHub deste repositório. Veja `docs/agents/issue-tracker.md`.

### Etiquetas de triagem

As cinco etiquetas padrão: needs-triage, needs-info, ready-for-agent, ready-for-human e wontfix. Veja `docs/agents/triage-labels.md`.

### Documentos do domínio

Um contexto só: `GLOSSARY.md` na raiz e decisões em `docs/adr/`. Veja `docs/agents/domain.md`.
