/* Testes de navegador com os dados fictícios do FakeGov.
   - Jornada: o que a pessoa vê bate com os arquivos de dados (totais, placar, donos).
   - Segurança: dados adulterados não viram link perigoso; nenhuma violação da CSP.
   - Caos: arquivos que não carregam, chegam cortados, com formato errado ou devagar nunca deixam a tela em branco. */
import { expect, test, type Page, type Route } from "@playwright/test";
import { readFileSync } from "node:fs";
import { abasAVista } from "./menu";

const dados = (rel: string) => JSON.parse(readFileSync(new URL(`../public/data/${rel}`, import.meta.url), "utf-8"));
const meta = dados("meta.json");
const pols: { id: string; nome: string; casa: string; total: number }[] = dados("politicos.json");
const vots: { id: string; sim: number; nao: number }[] = dados("votacoes.json");
const empresas: { cnpj: string }[] = dados("empresas.json");
const ANO = String(meta.anos[meta.anos.length - 1]);
const brl = (v: number, centavos = false) =>
  new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL", maximumFractionDigits: centavos ? 2 : 0 }).format(v);
const sp = (s: string) => s.replace(/\s/g, " ");

/** Guarda erros de JavaScript e violações de CSP; o teste falha se aparecer algum. */
function vigiar(page: Page) {
  const erros: string[] = [];
  page.on("pageerror", (e) => erros.push(`pageerror: ${e.message}`));
  page.on("console", (m) => { if (m.type() === "error" && !/Failed to load resource|Erro ao mostrar/.test(m.text())) erros.push(m.text()); });
  page.on("dialog", (d) => { erros.push(`dialog: ${d.message()}`); d.dismiss(); });
  // Fotos e fontes de fora: resposta local, o teste não depende da internet
  page.route(/^https:\/\/(?!localhost)/, (r) => r.fulfill({ status: 200, contentType: "image/png", body: Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=", "base64") }));
  return erros;
}

test.describe("jornada", () => {
  test("início mostra o total do ano igual ao meta.json", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./");
    await expect(page.locator(".hero .big")).toBeVisible();
    const v = meta.total_por_ano[ANO];
    const curto = v >= 1e6 ? `R$ ${(v / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mi`
      : `R$ ${(v / 1e3).toLocaleString("pt-BR", { maximumFractionDigits: 0 })} mil`;
    expect(sp(await page.locator(".hero .big").innerText())).toBe(curto);
    // Conta só quem usou a cota no ano (não todos da legislatura: em 2026 o site dizia 1087, mas só 658 tinham nota)
    const noAno = dados("politicos.json").filter((p: { por_ano: Record<string, { total?: number }> }) => (p.por_ano[ANO]?.total || 0) > 0).length;
    await expect(page.locator(".hero")).toContainText(`os ${noAno} deputados federais e senadores`);
    expect(erros).toEqual([]);
  });

  test("busca e página do parlamentar com o total certo", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols.filter((x) => x.casa === "camara").sort((a, b) => b.total - a.total)[0];
    await page.goto("./");
    await page.getByLabel("Procure seu deputado ou senador").fill(p.nome);
    await page.locator(".list a", { hasText: p.nome }).first().click();
    await expect(page).toHaveURL(new RegExp(`#/p/${p.id}`));
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(p.nome);
    const detalhe = dados(`p/${p.id}.json`);
    await expect(page.locator("main")).toContainText(sp(brl(detalhe.anos[ANO].total)));
    await page.getByRole("tab", { name: "Votos" }).click();
    await expect(page.locator("main")).toContainText(/Sim|Não/);
    expect(erros).toEqual([]);
  });

  test("todas as notas do ano com a categoria de cada uma e filtro por categoria", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols.filter((x) => x.casa === "camara").sort((a, b) => b.total - a.total)[0];
    const d = dados(`p/${p.id}.json`).anos[ANO];
    const x: { colunas: string[]; notas: (string | number)[][] } = dados(`p/notas/${p.id}-${ANO}.json`);
    expect(x.notas.length).toBe(d.n_notas);
    const iCat = x.colunas.indexOf("categoria"), iValor = x.colunas.indexOf("valor");
    // As notas ficam recolhidas no perfil; o título do item traz quantas são, e ?ver=notas abre direto
    await page.goto(`./#/p/${p.id}`);
    await expect(page.locator("#ver-notas")).toContainText(`(${d.n_notas.toLocaleString("pt-BR")})`);
    await page.getByRole("button", { name: /Todas as notas fiscais/ }).click();
    await expect(page).toHaveURL(/ver=notas/);
    const sec = page.locator("#todas-notas");
    await expect(sec.locator("tbody tr").first()).toContainText(String(x.notas[0][iCat]));
    const cat = String(x.notas[x.notas.length - 1][iCat]);
    const da = x.notas.filter((n) => n[iCat] === cat);
    await sec.getByLabel("Tipo de despesa").selectOption(cat);
    const soma = da.reduce((s, n) => s + Number(n[iValor]), 0);
    await expect(sec.getByRole("status")).toContainText(sp(brl(soma, true)));
    await expect(sec.locator("tbody tr")).toHaveCount(Math.min(da.length, 50));
    expect(erros).toEqual([]);
  });

  test("histórico da cota: soma dos anos e o maior gastador batem com o arquivo", async ({ page }) => {
    const erros = vigiar(page);
    const h = dados("historico.json");
    const linhas: { total: number; total_hoje: number | null }[] = h.anos;
    await page.goto("./#/politicos");
    await page.getByRole("link", { name: /cota parlamentar desde 2008/ }).click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(`desde ${h.inicio}`);
    const soma = linhas.reduce((s, x) => s + (x.total_hoje ?? x.total), 0);
    await expect(page.locator(".historico")).toContainText(sp(brl(soma)));
    await page.getByRole("button", { name: "Valores da época" }).click();
    await expect(page.locator(".historico")).toContainText(sp(brl(linhas.reduce((s, x) => s + x.total, 0))));
    await page.getByRole("button", { name: "Câmara", exact: true }).click();
    const maior = h.maiores.camara[0];
    await expect(page.locator(".historico table").first()).toContainText(maior.nome);
    expect(erros).toEqual([]);
  });

  test("patrimônio declarado: o maior da lista e o perfil batem com o arquivo do TSE", async ({ page }) => {
    const erros = vigiar(page);
    const d = dados("patrimonio.json");
    const maior = d.politicos[0];
    await page.goto("./#/politicos");
    await page.getByRole("link", { name: /Patrimônio declarado ao TSE/ }).click();
    const primeira = page.locator(".patrimonio table").first().locator("tbody tr").first();
    await expect(primeira).toContainText(maior.nome);
    await expect(primeira).toContainText(sp(brl(maior.ultimo.total)));
    await primeira.getByRole("link", { name: maior.nome }).click();
    // O link da lista abre o perfil com o patrimônio já aberto (?ver=patrimonio)
    await expect(page).toHaveURL(/ver=patrimonio/);
    const bloco = page.locator(".patrimonio-politico");
    await expect(bloco).toContainText(sp(brl(maior.ultimo.total)));
    await expect(bloco.getByRole("link", { name: String(maior.ultimo.ano) }).first()).toHaveAttribute("href", /dadosabertos\.tse\.jus\.br/);
    expect(erros).toEqual([]);
  });

  test("gasto com assessores: a tabela soma a bancada inteira e as medidas batem com o arquivo", async ({ page }) => {
    const erros = vigiar(page);
    const g = dados("gabinetes.json");
    const ufs: { uf: string; verba: number; teto: number; cadeiras: number; populacao: number }[] = g.anos[ANO].ufs;
    await page.goto("./#/politicos");
    await page.getByRole("link", { name: /compare os estados de forma justa/ }).click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("comparar de forma justa");
    await expect(page.locator(".gab-perguntas")).toContainText(sp(brl(g.regras.teto_mensal, true)));
    // linha do Brasil: soma da verba de todos os estados
    const total = ufs.reduce((s, u) => s + u.verba, 0);
    const curto = `R$ ${(total / 1e6).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} mi`;
    await expect(page.locator(".gab-tabela tr.total")).toContainText(curto);
    // "Habitantes por deputado": o primeiro da lista é o que tem mais gente por cadeira
    await page.getByRole("button", { name: "Habitantes por deputado" }).click();
    const maior = ufs.slice().sort((a, b) => b.populacao / b.cadeiras - a.populacao / a.cadeiras)[0];
    await expect(page.locator(".bars .bar-row").first()).toContainText(Math.round(maior.populacao / maior.cadeiras).toLocaleString("pt-BR"));
    expect(erros).toEqual([]);
  });

  test("dia a dia: calendário, ponto para conferir com links e o dia aberto com presença e notas", async ({ page }) => {
    const erros = vigiar(page);
    // o FakeGov põe uma refeição em Recife num dia de sessão presencial em Brasília do primeiro deputado
    const p = pols.find((x) => x.casa === "camara" && dados(`p/${x.id}.json`).anos[ANO]?.agenda?.conferir)!;
    const ag = dados(`p/agenda/${p.id}-${ANO}.json`);
    const c = ag.conferir[0];
    await page.goto(`./#/p/${p.id}`);
    await page.getByRole("tab", { name: "Dia a dia" }).click();
    await expect(page).toHaveURL(/aba=agenda/);
    await expect(page.locator(".agenda .card").nth(0)).toContainText(String(ag.resumo.dias_presenca));
    await page.locator(".ag-filtros").getByRole("tab", { name: /Para conferir/ }).click();
    await expect(page.locator(".ag-linha")).toHaveCount(ag.resumo.conferir);
    await page.locator(".ag-linha").first().click();
    await expect(page).toHaveURL(new RegExp(`dia=${c.data}`));
    const ponto = page.locator(".ag-ponto").first();
    await expect(ponto).toContainText(`${c.cidade} (${c.uf})`);
    await expect(ponto).toContainText(sp(brl(c.valor, true)));
    await expect(ponto.getByRole("link", { name: /lista de presença/ }).first()).toHaveAttribute("href", `https://dadosabertos.camara.leg.br/api/v2/eventos/${c.eventos[0]}/deputados`);
    await expect(page.locator(".ag-eventos li").first()).toContainText("Brasília");
    await expect(page.locator(".ag-notas tbody tr", { hasText: c.fornecedor })).toContainText(`${c.cidade} (${c.uf})`);
    // busca por cidade acha o dia; o calendário pinta o dia de vermelho
    await page.locator(".ag-filtros").getByRole("tab", { name: /Todos os dias/ }).click();
    await page.getByLabel("Buscar nos dias do ano").fill(c.cidade.toLowerCase());
    await expect(page.locator(".ag-linha", { hasText: "Conferir" }).first()).toBeVisible();
    await expect(page.locator(`.calendario .cal-dia.ag-conferir`).first()).toBeVisible();
    // endereço com o dia abre direto no dia (dá para mandar o link)
    await page.goto(`./#/p/${p.id}?aba=agenda&dia=${c.data}`);
    await expect(page.locator(".ag-painel h3")).toBeVisible();
    await expect(page.locator(".ag-refeicoes li")).toHaveCount(ag.conferir.filter((x: { data: string }) => x.data === c.data).length);
    expect(erros).toEqual([]);
  });

  test("campanha: doador que é sócio de empresa paga no mandato, com fonte do TSE e CPF mascarado", async ({ page }) => {
    const erros = vigiar(page);
    const d = dados("p/campanha/dep-1000.json");
    const lig = d.ligacoes.find((x: { tipo: string; comum?: boolean }) => x.tipo === "doador_socio" && !x.comum);
    await page.goto("./#/p/dep-1000");
    await page.getByRole("tab", { name: "Campanha" }).click();
    await expect(page).toHaveURL(/aba=campanha/);
    const card = page.getByTestId("ligacao-doador_socio").first();
    await expect(card).toContainText(lig.doador.nome);
    await expect(card).toContainText(lig.doador.doc);
    await expect(card).toContainText(sp(brl(lig.doacao)));
    await expect(card.getByRole("link", { name: /TSE/ })).toHaveAttribute("href", /^https:\/\/dadosabertos\.tse\.jus\.br\//);
    await expect(card.getByRole("link", { name: lig.empresa.nome })).toHaveAttribute("href", `#/e/${lig.empresa.cnpj}`);
    // as contas de cada campanha, da mais nova para a mais antiga, com o aviso de contas abertas no ano recente
    await expect(page.getByRole("tab", { name: /2022/ })).toBeVisible();
    await page.getByRole("tab", { name: /2022/ }).click();
    await expect(page.locator("body")).toContainText(sp(brl(d.campanhas.find((c: { ano: number }) => c.ano === 2022).receitas.total)));
    await expect(page.locator("body")).not.toContainText(/\d{3}\.\d{3}\.\d{3}-\d{2}/);
    // a empresa mostra a mesma ligação, com link de volta para a aba
    await page.goto(`./#/e/${lig.empresa.cnpj}`);
    await expect(page.getByRole("link", { name: "Deputado Ficticio 00" }).first()).toHaveAttribute("href", "#/p/dep-1000?aba=campanha");
    expect(erros).toEqual([]);
  });

  test("dia a dia do senador: votos do dia e nenhum ponto para conferir", async ({ page }) => {
    const erros = vigiar(page);
    const s = pols.find((x) => x.casa === "senado" && dados(`p/${x.id}.json`).anos[ANO]?.agenda)!;
    const ag = dados(`p/agenda/${s.id}-${ANO}.json`);
    const dia = Object.keys(ag.dias).find((k) => ag.dias[k].v)!;
    await page.goto(`./#/p/${s.id}?aba=agenda&dia=${dia}`);
    await expect(page.locator(".ag-filtros").getByRole("tab", { name: /Para conferir/ })).toHaveCount(0);
    await expect(page.locator(".ag-votos li").first()).toBeVisible();
    await expect(page.locator(".agenda")).toContainText("No Senado não apontamos pontos para conferir");
    expect(erros).toEqual([]);
  });

  test("quem saiu do cargo no meio do mandato aparece, também pelo nome antigo", async ({ page }) => {
    // Caso da deputada Dayany Bittencourt (antes "Dayany do Capitão"): suplente que devolveu a vaga ao titular
    const erros = vigiar(page);
    const p = pols.find((x) => (x as { em_exercicio?: boolean }).em_exercicio === false && x.casa === "camara")!;
    const antigo: string = dados(`p/${p.id}.json`).outros_nomes[0];
    await page.goto("./");
    await page.getByLabel("Procure seu deputado ou senador").fill(antigo);
    await page.locator(".list a", { hasText: p.nome }).first().click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(p.nome);
    await expect(page.locator(".profile")).toContainText("Fora do cargo hoje");
    await expect(page.locator("main")).toContainText(sp(brl(dados(`p/${p.id}.json`).anos[ANO].total)));
    await page.goto("./#/politicos");
    await page.locator("#filtro-situacao").selectOption("fora");
    await expect(page.locator(".list .person", { hasText: p.nome })).toBeVisible();
    await page.locator("#filtro-situacao").selectOption("exercicio");
    await expect(page.locator(".list .person", { hasText: p.nome })).toHaveCount(0);
    expect(erros).toEqual([]);
  });

  test("votação mostra o placar do arquivo", async ({ page }) => {
    const erros = vigiar(page);
    const v = vots[0];
    await page.goto(`./#/v/${v.id}`);
    await expect(page.locator("main")).toContainText(`Sim ${v.sim} · Não ${v.nao}`);
    expect(erros).toEqual([]);
  });

  test("empresa com holding mostra a pessoa dona no fim da cadeia", async ({ page }) => {
    const erros = vigiar(page);
    const alvo = empresas.find((e) => (dados(`e/${e.cnpj}.json`).donos_finais || []).some((d: { fim: string }) => d.fim === "pessoa"));
    expect(alvo).toBeTruthy();
    await page.goto(`./#/e/${alvo!.cnpj}`);
    await expect(page.locator("main")).toContainText("DONA FINAL");
    expect(erros).toEqual([]);
  });

  test("incentivos: quem recebeu mais, donos e quem deu mais batem com os arquivos", async ({ page }) => {
    const erros = vigiar(page);
    const inc = dados(`incentivos/${ANO}.json`);
    const maior = inc.pagamentos.top[0];
    await page.goto("./#/incentivos");
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Quem ganha com o dinheiro público");
    // para onde vai o dinheiro: setor privado e setor público, com o maior recebedor público
    const destino = inc.pagamentos.destino;
    const secDestino = page.locator("section", { has: page.getByRole("heading", { name: /setor privado ou setor público/ }) });
    await expect(secDestino).toContainText(destino.publico.top[0].nome);
    await expect(secDestino).toContainText(sp(brl(destino.publico.top[0].valor)));
    const tabela = page.locator(".inc-tabela");
    await expect(tabela.locator("tbody tr").first()).toContainText(maior.nome);
    await expect(tabela.locator("tbody tr").first()).toContainText(sp(brl(maior.valor)));
    await expect(tabela.locator("tbody tr").first()).toContainText(maior.donos[0]);
    // renúncia fiscal: o ano padrão é o último completo
    const idx = dados("incentivos/indice.json");
    const anoR = idx.anos_renuncia.filter((a: { parcial: boolean }) => !a.parcial).pop().ano;
    const ren = dados(`incentivos/renuncia-${anoR}.json`);
    await page.getByRole("group", { name: "De onde vem o dinheiro" }).first().getByRole("button", { name: "Deixou de pagar imposto" }).click();
    await expect(tabela.locator("tbody tr").first()).toContainText(ren.top[0].nome);
    await expect(tabela.locator("tbody tr").first()).toContainText(sp(brl(ren.top[0].valor)));
    // quem deu mais: partidos das emendas
    for (const p of inc.emendas.partidos) await expect(page.locator("main")).toContainText(p.sigla);
    await expect(page.locator(".emd-autor").first()).toContainText(inc.emendas.politicos[0].nome);
    // a empresa abre com os donos e o que recebeu do governo
    await page.getByRole("button", { name: "Recebeu do governo" }).first().click();
    // tocar no nome abre a explicação: de onde veio o dinheiro, com os links oficiais
    const linha = tabela.locator("tbody tr").first();
    await linha.getByText(maior.nome, { exact: true }).first().click();
    await expect(linha.locator(".inc-explica-corpo")).toBeVisible();
    await expect(linha.locator(".inc-explica-corpo")).toContainText(maior.orgaos[0][0]);
    await expect(linha.locator(`.inc-explica-corpo a[href$="pessoa-juridica/${maior.cnpj}"]`)).toBeVisible();
    await linha.getByRole("link", { name: /Donos, outras empresas/ }).click();
    await expect(page).toHaveURL(new RegExp(`#/e/${maior.cnpj}`));
    await expect(page.locator("main")).toContainText("Pagamentos do governo federal");
    await expect(page.locator("main")).toContainText(maior.donos[0]);
    // e o dinheiro de cada ano, com o que explica o valor
    const emp = dados(`e/${maior.cnpj}.json`);
    const bloco = page.locator(".ano-bloco", { has: page.getByRole("heading", { name: ANO, exact: true }) });
    await expect(bloco).toContainText(sp(brl(emp.governo.anos[ANO].valor)));
    await expect(bloco).toContainText(emp.governo.anos[ANO].cats[0][0]);
    expect(erros).toEqual([]);
  });

  test("emendas Pix: a prefeitura mostra o plano, as metas e a quem pagou, com a fonte", async ({ page }) => {
    const erros = vigiar(page);
    const idx = dados(`emendas/destino/${ANO}.json`);
    const b = idx.beneficiarios[0];
    const det = dados(`emendas/destino/${ANO}/${b.cnpj}.json`);
    await page.goto(`./#/emendas?ano=${ANO}`);
    const sec = page.locator("#destino-pix");
    await expect(sec).toContainText(`${idx.n_gastos} pagamentos`);
    await sec.locator(".pix-benef summary").first().click();
    await expect(sec.locator(".pix-det")).toContainText(det.recebedores[0].nome);
    await expect(sec.locator(".pix-det")).toContainText(sp(brl(det.recebedores[0].valor)));
    await expect(sec.locator(".pix-plano").first()).toContainText(det.planos[0].objeto);
    await expect(sec.locator(".pix-plano").first()).toContainText(det.planos[0].executores[0].metas[0].nome);
    await expect(sec.getByRole("link", { name: /Transferegov/ }).first()).toHaveAttribute("href", /^https:\/\//);
    // pessoa física: só o nome, sem CPF
    await expect(sec).toContainText("(pessoa física)");
    await expect(sec).not.toContainText("456.789");
    // a mesma emenda, aberta pela ficha do parlamentar
    const p = det.planos[0];
    const autor = page.locator(".emd-autor:not(.pix-benef)", { hasText: new RegExp(p.parlamentar, "i") }).first();
    await autor.locator(":scope > summary").click();
    await autor.locator(".emd-pix summary").click();
    await autor.getByRole("button", { name: /Em que foi gasto/ }).first().click();
    await expect(autor.locator(".pix-plano").first()).toContainText("Pagamentos que a prefeitura informou");
    expect(erros).toEqual([]);
  });

  test("incentivos: sem dados do ano do menu, mostra o ano mais recente que existe e avisa", async ({ page }) => {
    const erros = vigiar(page);
    const ANTES = String(Number(ANO) - 1);
    const idx = dados("incentivos/indice.json");
    const inc = dados(`incentivos/${ANO}.json`);
    await page.route("**/data/incentivos/indice.json", (r) => r.fulfill({ json: { ...idx, anos: [Number(ANTES)], anos_renuncia: [] } }));
    await page.route(`**/data/incentivos/${ANTES}.json`, (r) => r.fulfill({ json: { ...inc, ano: Number(ANTES) } }));
    await page.goto("./#/incentivos");
    await expect(page.locator(".aviso-ano")).toContainText(`Ainda não temos os pagamentos de ${ANO}`);
    await expect(page.locator(".aviso-ano")).toContainText(`são de ${ANTES}`);
    await expect(page.locator(".inc-tabela tbody tr").first()).toContainText(inc.pagamentos.top[0].nome);
    await expect(page.locator("main")).toContainText("O arquivo ainda não foi baixado do Portal da Transparência");
    expect(erros).toEqual([]);
  });

  test("arrecadação e gastos: primeira aba, abre no ano mais recente e os sinais batem com o arquivo", async ({ page }) => {
    const erros = vigiar(page);
    const idx = dados("financas/indice.json");
    const ultimo = String(Math.max(...idx.anos));
    const fin = dados(`financas/${ultimo}.json`);
    await page.goto("./");
    // Seção Dinheiro: a primeira aba é Arrecadação e gastos
    await page.locator("nav.nav a", { hasText: "Dinheiro" }).click();
    await expect(page.locator(".abas-secao [role=tab]").first()).toHaveText("Arrecadação e gastos");
    await expect(page.locator(".abas-secao [role=tab]").first()).toHaveAttribute("aria-selected", "true");
    await expect(page.locator(".fin-ano[aria-pressed=true]")).toHaveText(ultimo);
    await expect(page.locator("[data-testid=kpi]")).toHaveCount(fin.kpis.length);
    const vermelhos = fin.kpis.filter((k: { nivel: string }) => k.nivel === "vermelho").length;
    await expect(page.locator("#sinais")).toContainText(`Vermelho (${vermelhos})`);
    await expect(page.locator("#destino")).toContainText(fin.funcoes.funcoes[0].nome);
    await expect(page.locator("#cargos")).toContainText("Comissionados sem concurso");
    await expect(page.locator("#poderes a[href^='https://apidatalake.tesouro.gov.br/']").first()).toBeVisible();
    // Outro ano: troca os números, sem somar os anos
    const antes = String(Number(ultimo) - 1);
    await page.locator(".fin-ano", { hasText: antes }).click();
    await expect(page.locator(".hero .eyebrow")).toContainText(antes);
    expect(erros).toEqual([]);
  });

  test("todas as páginas do menu abrem sem erro", async ({ page }) => {
    const erros = vigiar(page);
    for (const rota of ["dinheiro", "politicos", "empresas", "votacoes", "votacoes/ja-votadas", "partidos", "emendas", "incentivos", "corrupcao", "corrupcao/banco-master", "corrupcao/punicoes", "sobre"]) {
      await page.goto(`./#/${rota}`);
      await expect(page.locator("main")).not.toBeEmpty();
      await expect(page.locator("main")).not.toContainText("Não foi possível");
    }
    expect(erros).toEqual([]);
  });

  test("corrupção: placar responde aos filtros e cada caso mostra pessoas, fontes e as três visões", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./#/corrupcao");
    const linhas = page.locator(".placar-linha");
    await expect(linhas.first()).toBeVisible();
    const antes = await linhas.count();
    // Só condenados: o placar encolhe ou fica igual
    for (const nome of ["Condenados (cabe recurso)", "Condenação anulada", "Réus", "Indiciados", "Investigados"]) {
      await page.getByRole("checkbox", { name: nome, exact: true }).uncheck();
    }
    expect(await linhas.count()).toBeLessThanOrEqual(antes);
    await page.locator(".caso-card", { hasText: "Mensalão" }).click();
    await expect(page.locator("h1")).toHaveText("Mensalão");
    await expect(page.locator(".pessoa-card").first()).toBeVisible();
    await expect(page.locator(".visao")).toHaveCount(3);
    const links = await page.locator(".pessoa-card a[href^='http']").evaluateAll((as) => as.map((a) => a.getAttribute("href") || ""));
    expect(links.length).toBeGreaterThan(10);
    expect(links.every((h) => h.startsWith("https://"))).toBe(true);
    await page.goto("./#/corrupcao/nao-existe");
    await expect(page.locator("main")).toContainText("Caso não encontrado");
    expect(erros).toEqual([]);
  });

  test("punições oficiais: lista, perfil do deputado e empresa batem com o arquivo, com link oficial e CPF mascarado", async ({ page }) => {
    const erros = vigiar(page);
    const sanc = dados("sancoes.json");
    expect(sanc.politicos.length).toBeGreaterThan(0);
    await page.goto("./#/corrupcao");
    await page.getByTestId("link-punicoes").getByRole("link").click();
    await expect(page.locator("h1")).toContainText("listas oficiais de punidos");
    await page.getByRole("tab", { name: /Todas/ }).click();
    for (const p of sanc.politicos) await expect(page.locator("main")).toContainText(p.nome);
    for (const e of sanc.empresas) await expect(page.locator("main")).toContainText(e.nome);
    const links = await page.locator(".punicao a[href^='http']").evaluateAll((as) => as.map((a) => a.getAttribute("href") || ""));
    expect(links.length).toBeGreaterThan(0);
    expect(links.every((h) => /^https:\/\/(portaldatransparencia\.gov\.br|contas\.tcu\.gov\.br|conecta-tcu\.apps\.tcu\.gov\.br|certidoes\.apps\.tcu\.gov\.br)\//.test(h))).toBe(true);
    expect(await page.locator("main").innerText()).not.toMatch(/\b\d{3}\.\d{3}\.\d{3}-\d{2}\b/);
    // perfil do deputado: a seção aparece com cada punição do arquivo
    const p = sanc.politicos[0];
    await page.goto(`./#/p/${p.id}`);
    await expect(page.getByTestId("punicoes-politico").locator(".punicao")).toHaveCount(p.registros.length);
    // empresa: com punição, a seção e o aviso no topo; sem punição, a frase de que não aparece
    const e = sanc.empresas.find((x: { registros: unknown[] }) => x.registros.length);
    await page.goto(`./#/e/${e.cnpj}`);
    await expect(page.getByTestId("punicoes-empresa")).toBeVisible();
    const limpa = empresas.find((x) => !sanc.empresas.some((y: { cnpj: string }) => y.cnpj === x.cnpj));
    await page.goto(`./#/e/${limpa!.cnpj}`);
    await expect(page.getByTestId("punicoes-empresa-nada")).toBeVisible();
    // senador nunca é ligado (a API do Senado não traz CPF)
    expect(sanc.politicos.every((x: { casa: string }) => x.casa === "camara")).toBe(true);
    expect(erros).toEqual([]);
  });

  test("punições: lista ainda sem dados não vira \"não aparece\" (primeira leitura do Portal em andamento)", async ({ page }) => {
    vigiar(page);
    const sanc = dados("sancoes.json");
    const vazias = ["ceis", "cnep", "ceaf"];
    const fontes = Object.fromEntries(Object.entries(sanc.fontes).map(([k, f]) =>
      [k, vazias.includes(k) ? { ...(f as object), situacao: "parcial", n: 0, lida_em: "" } : f]));
    await page.route("**/data/sancoes.json", (r) => r.fulfill({ json: { ...sanc, fontes } }));
    const limpa = empresas.find((x) => !sanc.empresas.some((y: { cnpj: string }) => y.cnpj === x.cnpj));
    await page.goto(`./#/e/${limpa!.cnpj}`);
    const nada = page.getByTestId("punicoes-empresa-nada");
    await expect(nada).toContainText("Ainda sem dados: CEIS, CNEP, CEAF");
    await expect(nada).not.toContainText("não aparecem nestas listas: CEIS");
    await expect(nada).toContainText("não aparecem nestas listas: TCU");
    await page.goto("./#/corrupcao/punicoes");
    await expect(page.getByTestId("punicoes-faltam")).toContainText("CEIS, CNEP, CEAF");
    await expect(page.locator("table")).toContainText("primeira leitura em andamento (ainda sem dados)");
  });

  test("políticos: filtros ficam no endereço e limpam com um clique", async ({ page }) => {
    const erros = vigiar(page);
    const p = dados("politicos.json")[0] as { uf: string; partido: string };
    await page.goto(`./#/politicos?uf=${p.uf}`);
    await expect(page.locator("#filtro-uf")).toHaveValue(p.uf);
    await page.locator("#filtro-partido").selectOption(p.partido);
    await expect(page).toHaveURL(new RegExp(`uf=${p.uf}.*partido=${encodeURIComponent(p.partido)}|partido=${encodeURIComponent(p.partido)}.*uf=${p.uf}`));
    await page.locator("#filtro-nome").fill("nome que não existe");
    await expect(page.locator(".empty", { hasText: "Ninguém com esses filtros" })).toBeVisible();
    await page.locator(".empty").getByRole("button", { name: "Limpar filtros" }).click();
    await expect(page.locator("#filtro-uf")).toHaveValue("");
    await expect(page.locator("#filtro-nome")).toHaveValue("");
    await expect(page.locator(".list .person").first()).toBeVisible();
    expect(erros).toEqual([]);
  });

  test("partidos: cadeiras contam só quem está no cargo hoje", async ({ page }) => {
    const erros = vigiar(page);
    const parts: { casa: string; n: number; n_exercicio?: number }[] = dados("partidos.json");
    const cadeiras = parts.filter((x) => x.casa === "camara").reduce((a, x) => a + (x.n_exercicio ?? x.n), 0);
    const hoje = dados("politicos.json").filter((x: { casa: string; em_exercicio?: boolean }) => x.casa === "camara" && x.em_exercicio !== false).length;
    expect(cadeiras).toBe(hoje);
    await page.goto("./#/partidos");
    await expect(page.locator(".card", { hasText: "Câmara" }).first()).toContainText(String(cadeiras));
    expect(erros).toEqual([]);
  });

  test("página longa: botão Menu volta ao topo", async ({ page }) => {
    vigiar(page);
    await page.goto("./#/politicos");
    await expect(page.locator(".list .person").first()).toBeVisible();
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect(page.locator(".voltar-menu")).toHaveCount(0);
    await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
    await page.locator(".voltar-menu").click();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBeLessThan(5);
  });

  test("sem rolagem lateral no celular", async ({ page }, info) => {
    test.skip(info.project.name !== "celular");
    vigiar(page);
    for (const rota of ["", `#/p/${pols[0].id}`, `#/p/${pols[0].id}?aba=agenda`, "#/votacoes", "#/votacoes/ja-votadas", "#/votacoes?aba=nova", "#/empresas", "#/incentivos", "#/dinheiro", "#/corrupcao", "#/corrupcao/mensalao", "#/corrupcao/banco-master", "#/corrupcao/punicoes"]) {
      await page.goto(`./${rota}`);
      await expect(page.locator("main")).not.toBeEmpty();
      const largura = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(largura, rota).toBeLessThanOrEqual(1);
    }
  });
});

test("projetos em andamento: pauta, autor, próximo passo e link oficial", async ({ page }) => {
  const erros = vigiar(page);
  const tra: { itens: { nome: string; grupos: string[]; url: string; autores: { id: string }[] }[] } = dados("tramitacao.json");
  // A aba Votações abre direto nos projetos em andamento; as já votadas ficam a um clique
  await page.goto("./#/votacoes");
  await expect(page.locator("h1")).toHaveText("Projetos em andamento");
  // "Como uma proposta vira lei" começa recolhido e abre com um toque no título
  await expect(page.locator(".caminho svg")).toBeHidden();
  await page.locator(".caminho > summary").click();
  await expect(page.locator(".caminho svg")).toBeVisible();
  await expect(page.locator(".caminho")).toContainText("Outra Casa");
  const naPauta = tra.itens.filter((i) => i.grupos.includes("pauta"));
  await expect(page.getByRole("tab", { name: `Na pauta (${naPauta.length})` })).toHaveAttribute("aria-selected", "true");
  const pl = tra.itens.find((i) => i.nome === "PL 101/2025")!;
  const cartao = page.locator("article.proj", { hasText: "PL 101/2025" });
  await expect(cartao).toContainText("Muda o Código de Trânsito");
  await expect(cartao).toContainText("Próximo passo:");
  await expect(cartao.locator(`a[href="${pl.url}"]`)).toBeVisible();
  await expect(cartao.locator(".proj-etapas")).toHaveAttribute("aria-label", "Etapa atual: Plenário");
  // A favor e contra: trechos dos documentos oficiais, com link
  const deb = cartao.locator(".proj-debate");
  // recolhido, com a contagem dos dois lados no título; abre com um toque
  await expect(deb.locator(".proj-debate-abre")).toContainText("a favor");
  await expect(deb.locator(".proj-lado.favor")).toBeHidden();
  await deb.locator(".proj-debate-abre").click();
  await expect(deb.locator(".proj-lado.favor")).toContainText("reduz em 60% o risco de morte");
  await expect(deb.locator(".proj-lado.contra")).toContainText("Deputado Ficticio 03");
  await expect(deb.locator(".proj-lado.contra a[href^='https://www.camara.leg.br/']")).toBeVisible();
  // Sem documento oficial contra: quem fala contra em notícias, marcado como fonte não oficial, com link da notícia
  const pl250 = page.locator("article.proj", { hasText: "PL 250/2024" });
  const deb250 = pl250.locator(".proj-debate");
  await expect(deb250.locator(".proj-debate-abre")).toContainText("2 contra em notícias");
  await deb250.locator(".proj-debate-abre").click();
  const contra250 = deb250.locator(".proj-lado.contra");
  await expect(contra250).toContainText("Ninguém registrou documento oficial contra");
  await expect(contra250.locator(".proj-noticia").first()).toContainText("Notícia · fonte não oficial");
  await expect(contra250.locator(".proj-noticia").first()).toContainText("Confederação Nacional de Municípios");
  await expect(contra250.locator("a[href='https://www.jornal-a.com.br/politica/transporte-escolar-rural']")).toBeVisible();
  // Proposta que veio da Câmara: mostra o deputado que a apresentou, não só "Câmara dos Deputados"
  await expect(page.locator("article.proj", { hasText: "PL 250/2024" })).toContainText("Deputado Ficticio 05");
  await expect(page.locator("article.proj", { hasText: "PL 250/2024" })).toContainText("começou na Câmara");
  await cartao.getByRole("link", { name: /Deputado Ficticio 00/ }).click();
  await expect(page).toHaveURL(new RegExp(`/p/${pl.autores[0].id}`));
  // Medidas provisórias: prazo oficial; recém-apresentadas: busca
  await page.goto("./#/votacoes/em-andamento?aba=mpv"); // endereço antigo continua valendo
  await expect(page.locator("article.proj", { hasText: "MPV 1400/2026" })).toContainText("Prazo:");
  await page.goto("./#/votacoes?aba=nova");
  await page.locator("#busca-projeto").fill("PEC 7");
  await expect(page.locator("article.proj")).toHaveCount(1);
  expect(erros).toEqual([]);
});

test("STF: cada julgamento diz o que está em julgamento, com a frase oficial do relatório e o link", async ({ page }) => {
  const erros = vigiar(page);
  const trib: { julgamentos: { processo: string; classe: string; objeto?: { texto: string; simples: string; link: string } }[]; classes: Record<string, string> } = dados("tribunais.json");
  await page.goto("./#/votacoes/tribunais");
  const com = trib.julgamentos.find((j) => j.objeto?.simples)!;
  const cartao = page.getByTestId("julgamento").filter({ hasText: com.processo }).first();
  const quadro = cartao.getByTestId("o-que-se-julga");
  // a explicação aparece à vista, marcada como explicação, com o link do relatório oficial
  await expect(quadro).toContainText(com.objeto!.simples);
  await expect(quadro).toContainText("Explicação do relatório oficial");
  await expect(quadro.getByRole("link", { name: /Ver o relatório/ })).toHaveAttribute("href", com.objeto!.link);
  // a frase oficial, sem mudar palavras, fica a um toque
  await cartao.getByRole("button", { name: /Texto oficial do relatório/ }).click();
  await expect(cartao).toContainText(com.objeto!.texto);
  // sem relatório lido: a explicação do tipo de ação e o link do processo
  const sem = trib.julgamentos.find((j) => !j.objeto)!;
  const q2 = page.getByTestId("julgamento").filter({ hasText: sem.processo }).first().getByTestId("o-que-se-julga");
  await expect(q2).toContainText(trib.classes[sem.classe]);
  expect(erros).toEqual([]);
});

test("barra dos projetos liga o nacional aos outros sites do Segredos Abertos", async ({ page }) => {
  await page.goto("./");
  const nav = page.getByRole("navigation", { name: "Projetos do Segredos Abertos" });
  await expect(nav.getByRole("link", { name: "Brasil" })).toHaveAttribute("href", "./");
  await expect(nav.getByRole("link", { name: "Minas Nossa" })).toHaveAttribute("href", "mg/");
  await expect(nav.getByRole("link", { name: "Eleição 2026" })).toHaveAttribute("href", "eleicao2026/");
  await expect(nav.getByRole("link", { name: "Terras Raras MG" })).toHaveAttribute("href", "terras-raras/");
  await expect(nav.locator('a[aria-current="page"]')).toHaveText("Brasil");
});

test.describe("quem me representa", () => {
  const rep = (rel: string) => dados(`representantes/${rel}`);

  test("da página inicial à cidade: todos os cargos, com quem saiu para disputar 2026", async ({ page }) => {
    const erros = vigiar(page);
    const m = rep("m/62910.json");
    const uf = rep(`uf/${m.uf}.json`);
    const idx = rep("indice.json");
    await page.goto("./");
    await page.getByLabel("Sua cidade").fill("campinas");
    await page.locator(".rep-sugestoes a", { hasText: "Campinas" }).click();
    await expect(page).toHaveURL(/#\/quem\/62910$/);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(`Quem representa Campinas (${m.uf})`);
    const main = page.locator("main");
    await expect(main).toContainText(m.prefeito.nome);
    await expect(main).toContainText(m.vice_prefeito.nome);
    await expect(main).toContainText("Deixou o cargo para disputar deputado federal");
    await expect(main).toContainText(`Câmara Municipal: ${m.vereadores.length} vereadores`);
    for (const v of m.vereadores) await expect(main).toContainText(v.nome);
    await expect(main).toContainText(uf.governador.nome);
    await expect(main).toContainText(idx.presidente.nome);
    // deputados federais e senadores do estado levam ao perfil com gastos e votos
    const d = uf.deputados_federais[0];
    await page.locator(".rep-parlamentares a", { hasText: d.nome }).first().click();
    await expect(page).toHaveURL(new RegExp(`#/p/${d.id}$`));
    // a última cidade fica guardada para a próxima visita
    await page.goto("./");
    await expect(page.getByRole("link", { name: "Ver de novo a última cidade que você procurou" })).toHaveAttribute("href", "#/quem/62910");
    expect(erros).toEqual([]);
  });

  test("patrimônio declarado ao TSE ao lado de cada eleito, com a fonte", async ({ page }) => {
    const erros = vigiar(page);
    const m = rep("m/71072.json");
    await page.goto("./#/quem/71072");
    const main = page.locator("main");
    const pref = main.locator(".rep-cartao", { hasText: m.prefeito.nome });
    await expect(pref).toContainText(sp(`Patrimônio declarado ao TSE na candidatura de ${m.eleicao}: ${brl(m.prefeito.patrimonio)}`));
    await expect(main.locator(".rep-cartao", { hasText: m.vice_prefeito.nome })).toContainText("Não declarou bens ao TSE");
    await expect(main.getByRole("link", { name: new RegExp(`Bens declarados pelos candidatos de ${m.eleicao}`) })).toHaveAttribute("href", /dadosabertos\.tse\.jus\.br/);
    expect(erros).toEqual([]);
  });

  test("nota de transparência da prefeitura e da câmara, marcando a que o tribunal não conferiu", async ({ page }) => {
    const erros = vigiar(page);
    const t = rep("t/71072.json");
    const c = t.ciclos[0];
    await page.goto("./#/quem/71072");
    const sec = page.getByTestId("transparencia-cidade");
    await expect(sec.getByRole("heading", { level: 2 })).toHaveText(`Transparência da prefeitura e da Câmara de ${t.nome}`);
    const [pref, cam] = [sec.getByTestId("nota-transparencia").nth(0), sec.getByTestId("nota-transparencia").nth(1)];
    await expect(pref).toContainText(c.prefeitura.indice.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
    await expect(pref).toContainText(c.prefeitura.nivel);
    await expect(pref).toContainText("Conferida pelo Tribunal de Contas");
    expect(c.camara.conferida).toBe(false);
    await expect(cam).toContainText("Só autoavaliação, não conferida");
    await expect(cam).toContainText("O Tribunal de Contas não conferiu");
    await expect(sec.getByRole("link", { name: `base do ciclo ${c.ano}` })).toHaveAttribute("href", c.arquivo);
    await sec.getByText("Notas dos anos anteriores").click();
    await expect(sec.locator("tbody tr")).toHaveCount(t.ciclos.length);
    // os órgãos do estado ficam recolhidos na parte do governo
    await page.goto("./#/quem/41238");
    const est = page.getByTestId("transparencia-estado");
    await est.getByText(/Nota de transparência dos órgãos de/).click();
    for (const o of rep("t/uf/MG.json").ciclos[0].orgaos) await expect(est).toContainText(o.nome);
    // cidade sem nenhuma nota: a seção não aparece
    await page.goto("./#/quem/40000");
    await expect(page.locator("main")).toContainText(rep("m/40000.json").prefeito.nome);
    await expect(page.getByTestId("transparencia-cidade")).toHaveCount(0);
    expect(erros).toEqual([]);
  });

  test("eleição suplementar, menos eleitos que cadeiras e Brasília", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./#/quem/40000");
    await expect(page.locator("main")).toContainText("foi refeita em 05/04/2026");
    await expect(page.locator("main")).toContainText(rep("m/40000.json").prefeito.nome);
    await expect(page.getByRole("link", { name: "Resultado da eleição suplementar no TSE" })).toHaveAttribute("href", rep("m/40000.json").suplementar.fonte);
    await page.goto("./#/quem/41238");
    await expect(page.locator("main")).toContainText("O TSE lista 4 vereadores eleitos para 5 cadeiras");
    await expect(page.locator("main")).toContainText("O TSE ainda não terminou a contagem dos votos para vereadores");
    // eleição anulada: sem prefeito, com o aviso oficial do TSE e a nova eleição marcada; Câmara eleita na suplementar
    const anulada = rep("m/40001.json");
    await page.goto("./#/quem/40001");
    const main = page.locator("main");
    await expect(main).toContainText("O TSE não tem prefeito eleito");
    await expect(main).toContainText("marcou nova eleição (suplementar) para prefeito em 06/12/2026");
    await expect(main).toContainText(anulada.aviso_tse.prefeito.mensagens[0]);
    await expect(main).toContainText("A eleição de 2024 para vereador foi refeita em 17/05/2026");
    for (const v of anulada.vereadores) await expect(main).toContainText(v.nome);
    await expect(main.getByRole("link", { name: "Arquivo oficial no site de resultados do TSE" }).first()).toHaveAttribute("href", anulada.aviso_tse.prefeito.fonte);
    // suplementar de uma cadeira só: a Câmara de 2024 fica e a página diz quem entrou
    await page.goto("./#/quem/62910");
    await expect(main).toContainText("refez a eleição de 1 cadeira");
    await expect(main).toContainText(`Eleito(s): ${rep("m/62910.json").suplementar_vereadores.eleitos[0].nome}`);
    await page.goto("./#/quem");
    await page.getByLabel("Digite a sua cidade").fill("brasilia");
    await page.locator(".rep-sugestoes a", { hasText: "Brasília" }).click();
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Quem representa Brasília");
    await expect(page.locator("main")).toContainText("não tem prefeito nem vereadores");
    await expect(page.locator("main")).toContainText("Câmara Legislativa: 2 deputados distritais");
    expect(erros).toEqual([]);
  });

  test("cidade que não existe e arquivo que não carrega não deixam a tela em branco", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./#/quem/abc");
    await expect(page.locator("main")).toContainText("Cidade não encontrada");
    await page.route(/representantes\/m\/71072\.json/, (r) => r.fulfill({ status: 500, body: "erro" }));
    await page.goto("./#/quem/71072");
    await expect(page.locator("main")).toContainText("Não foi possível carregar");
    expect(erros).toEqual([]);
  });
});

test.describe("idiomas e buscadores", () => {
  test("troca para inglês e espanhol e volta para português", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./");
    await expect(page.getByRole("navigation", { name: "Projetos do Segredos Abertos" })).toBeVisible();
    await page.locator(".linguas").getByRole("link", { name: "EN", exact: true }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.getByRole("navigation", { name: "Segredos Abertos projects" })).toBeVisible();
    await expect(page.locator("nav.nav")).toContainText("Politicians");
    await expect(page.locator(".linguas").getByRole("link", { name: "ES", exact: true })).toHaveAttribute("href", /lang=es/);
    await page.locator(".linguas").getByRole("link", { name: "ES", exact: true }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await expect(page.getByRole("navigation", { name: "Proyectos de Segredos Abertos" })).toBeVisible();
    await expect(page.locator("nav.nav")).toContainText("Votaciones");
    // A escolha fica guardada: abrir de novo sem ?lang= continua em espanhol
    await page.goto("./");
    await expect(page.locator("html")).toHaveAttribute("lang", "es");
    await page.locator(".linguas").getByRole("link", { name: "PT", exact: true }).click();
    await expect(page.locator("html")).toHaveAttribute("lang", "pt-BR");
    await expect(page.locator("nav.nav")).toContainText("Votações");
    expect(erros).toEqual([]);
  });

  test("em inglês, a página de um político traduz os rótulos e mantém o nome", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols[0];
    await page.goto(`./?lang=en#/p/${p.id}`);
    await expect(page.locator("h1")).toContainText(p.nome);
    await expect(page.locator("nav.nav")).not.toContainText("Votações");
    expect(erros).toEqual([]);
  });

  test("cabeçalho tem hreflang, canonical e dados estruturados", async ({ page }) => {
    await page.goto("./");
    for (const l of ["pt-BR", "en", "es", "x-default"]) await expect(page.locator(`link[rel=alternate][hreflang="${l}"]`)).toHaveCount(1);
    await expect(page.locator("link[rel=canonical]")).toHaveCount(1);
    const ld = JSON.parse((await page.locator('script[type="application/ld+json"]').first().textContent()) || "{}");
    expect(JSON.stringify(ld)).toContain("Dataset");
  });

  test("páginas simples para buscadores e IAs: político, robots.txt, sitemap e llms.txt", async ({ page, request }) => {
    const robots = await (await request.get("./robots.txt")).text();
    expect(robots).toMatch(/GPTBot/);
    expect(robots).toMatch(/ClaudeBot/);
    expect(robots).toMatch(/Sitemap: https:\/\/.+sitemap\.xml/);
    expect(await (await request.get("./sitemap.xml")).text()).toContain("sitemap-paginas.xml");
    const mapa = await (await request.get("./sitemap-paginas.xml")).text();
    expect(mapa).toContain("/politico/");
    expect(await (await request.get("./llms.txt")).text()).toContain("Segredos Abertos");
    const p = pols[0];
    const url = (mapa.match(new RegExp(`https://[^<]*/politico/[^<]*-${p.id}\\.html`)) || [])[0];
    expect(url).toBeTruthy();
    for (const pre of ["", "en/", "es/"]) {
      await page.goto("./" + pre + new URL(url!).pathname.replace(/^.*\/politico\//, "politico/"));
      await expect(page.locator("h1")).toContainText(p.nome);
      await expect(page.locator(`a[href*="#/p/${p.id}"]`).first()).toBeVisible();
    }
    // imagem de prévia (WhatsApp, redes): o cartão gravado por scripts/cartoes.mjs
    const og = await page.locator('meta[property="og:image"]').getAttribute("content");
    expect(og).toMatch(new RegExp(`/cartao/${p.id}\\.jpg$`));
    const img = await request.get("./cartao/" + p.id + ".jpg");
    expect(img.ok()).toBeTruthy();
    expect(img.headers()["content-type"]).toContain("image/jpeg");
    await expect(page.locator('meta[name="twitter:card"]')).toHaveAttribute("content", "summary_large_image");
  });

  test("perfil: compartilhar gera a imagem do feed e do stories e o link da página", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols[0];
    await page.goto(`./#/p/${p.id}`);
    await page.getByRole("button", { name: "Compartilhar" }).click();
    const previa = page.locator("img.compartilhar-previa");
    await expect(previa).toBeVisible();
    const tamanho = () => previa.evaluate((i: HTMLImageElement) => [i.naturalWidth, i.naturalHeight]);
    await expect.poll(tamanho).toEqual([1080, 1350]);
    await page.getByRole("button", { name: /Stories/ }).click();
    await expect.poll(tamanho).toEqual([1080, 1920]);
    await expect(page.getByRole("link", { name: "Baixar imagem" })).toHaveAttribute("download", /stories\.png$/);
    expect(erros).toEqual([]);
  });
});

test.describe("gráficos", () => {
  test("barra das partes sobre a lista, mapa por estado e comparação de anos", async ({ page }) => {
    const erros = vigiar(page);
    await page.goto("./#/dinheiro");
    // a área de governo aparece na lista e na barra das partes em cima; clicar num pedaço mostra o valor dele
    const area = page.locator("section#destino .com-rosca").nth(1);
    const pedaco = area.locator(".compo-seg", { hasText: /%/ }).first();
    await expect(pedaco).toBeVisible();
    await expect(area.locator(".com-rosca-lista")).toContainText("Encargos Especiais");
    await pedaco.click();
    await expect(area.locator(".compo-pct")).toContainText("do total");
    // mapa com os 27 estados e o botão que passa pelos anos
    const mapa = page.locator("section#quem-pagou .mapa-anos");
    await mapa.scrollIntoViewIfNeeded();
    await expect(mapa.locator(".mapa-uf path")).toHaveCount(27);
    await mapa.getByRole("button", { name: "O que mudou" }).click();
    await expect(mapa.locator(".mapa-uf path")).toHaveCount(27);
    // dois anos lado a lado: dois mapas e a mudança de cada estado em %
    await mapa.getByRole("button", { name: "Dois anos lado a lado" }).click();
    await expect(mapa.locator(".mapa-uf path")).toHaveCount(54);
    await expect(mapa.locator(".mapa-mudanca li").first()).toContainText("%");
    // sinais no fim da página, com a tendência dos anos
    const sinais = page.locator("section#sinais");
    await sinais.scrollIntoViewIfNeeded();
    await expect(sinais.locator(".fin-tendencia").first()).toBeVisible();
    expect(erros).toEqual([]);
  });

  test("lista embaixo da barra das partes: mesma ordem, mesma cor e destaque ao clicar", async ({ page }) => {
    const erros = vigiar(page);
    for (const rota of ["./#/dinheiro", "./#/empresas", "./#/emendas"]) {
      await page.goto(rota);
      await page.waitForLoadState("networkidle");
      const caixas = page.locator(".com-rosca");
      const n = await caixas.count();
      for (let k = 0; k < n; k++) {
        const caixa = caixas.nth(k);
        // ordem e cor de cada pedaço, como estão na tela
        const pedacos = await caixa.locator(".compo-seg").evaluateAll((els) => els.map((e) => ({ nome: (e as HTMLElement).dataset.nome!, cor: getComputedStyle(e).backgroundColor })));
        const linhas = await caixa.locator(".com-rosca-lista [data-fatia]").evaluateAll((els) => els.map((e) => ({ nome: (e as HTMLElement).dataset.fatia!, cor: getComputedStyle(e).getPropertyValue("--cor-fatia").trim() })));
        expect(linhas.length, `${rota}: lista ${k} ligada à barra`).toBeGreaterThan(0);
        // a ordem das linhas (sem repetir "Outros") é a ordem dos pedaços
        const ordem = linhas.map((l) => l.nome).filter((x, i, a) => a.indexOf(x) === i);
        expect(ordem, `${rota}: ordem da lista ${k}`).toEqual(pedacos.map((p) => p.nome).filter((x) => ordem.includes(x)));
        // a cor da linha é a cor do pedaço (a variável vira cor de verdade no navegador)
        const cores = await caixa.locator(".com-rosca-lista [data-fatia]").evaluateAll((els) => els.map((e) => {
          const t = document.createElement("i"); t.style.background = getComputedStyle(e).getPropertyValue("--cor-fatia"); e.append(t);
          const c = getComputedStyle(t).backgroundColor; t.remove(); return c;
        }));
        linhas.forEach((l, i) => expect(cores[i], `${rota}: cor de ${l.nome}`).toBe(pedacos.find((p) => p.nome === l.nome)!.cor));
        // clicar no pedaço destaca a linha dele e apaga as outras; clicar de novo desfaz
        const alvo = pedacos[0].nome;
        const seg = caixa.locator(".compo-seg").first();
        await seg.scrollIntoViewIfNeeded();
        await seg.click();
        await page.mouse.move(0, 0);
        await expect(caixa.locator(`.com-rosca-lista .realce`).first()).toHaveAttribute("data-fatia", alvo);
        await expect(caixa.locator(`.com-rosca-lista [data-fatia]:not([data-fatia="${alvo}"])`).first()).toHaveClass(/apagado/);
        await seg.click();
        await page.mouse.move(0, 0);
        await expect(caixa.locator(".com-rosca-lista .realce")).toHaveCount(0);
        // clicar na linha destaca o pedaço
        const linha = caixa.locator(".com-rosca-lista [data-fatia]").last();
        const dono = await linha.getAttribute("data-fatia");
        await linha.click({ position: { x: 5, y: 5 } });
        await page.mouse.move(0, 0);
        await expect(caixa.locator(`.compo-seg[data-nome="${dono}"]`)).toHaveClass(/fixo/);
      }
    }
    expect(erros).toEqual([]);
  });

  test("números grandes cabem no quadro", async ({ page }) => {
    await page.goto("./#/dinheiro");
    await expect(page.locator(".stat .value").first()).toBeVisible();
    const vazam = await page.locator(".stat .value").evaluateAll((els) => els.filter((e) => {
      const c = e.closest(".card")!.getBoundingClientRect(), r = e.getBoundingClientRect();
      return r.right > c.right + 1;
    }).length);
    expect(vazam).toBe(0);
  });
});

test.describe("segurança", () => {
  test("CSP no HTML publicado", async ({ page }) => {
    await page.goto("./");
    const csp = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute("content");
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("object-src 'none'");
  });

  test("dados adulterados não viram link javascript:", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols[0];
    const ruim = "javascript:alert(document.domain)";
    await page.route(`**/data/p/${p.id}.json`, async (r) => {
      const x = dados(`p/${p.id}.json`);
      x.fonte = ruim; x.foto = ruim;
      for (const a of Object.values(x.anos) as { maiores_notas: { url: string }[] }[]) a.maiores_notas.forEach((n) => (n.url = ruim));
      await r.fulfill({ json: x });
    });
    await page.route(`**/data/p/notas/${p.id}-*.json`, async (r) => {
      const x = dados(`p/notas/${p.id}-${ANO}.json`);
      const i = x.colunas.indexOf("url");
      x.notas.forEach((n: string[]) => (n[i] = ruim));
      await r.fulfill({ json: x });
    });
    await page.goto(`./#/p/${p.id}?ver=notas`);
    await expect(page.getByRole("heading", { level: 1 })).toHaveText(p.nome);
    await expect(page.locator("#todas-notas tbody tr").first()).toBeVisible();
    expect(await page.locator('a[href^="javascript:" i], img[src^="javascript:" i]').count()).toBe(0);
    // Só os links visíveis: os de celular ficam escondidos no computador (e vice-versa) e o clique de teste esperaria por eles
    for (const a of await page.locator("a:visible").all()) await a.click({ trial: true, timeout: 2000 }).catch(() => {});
    expect(erros).toEqual([]);
  });

  test("texto com HTML nos dados aparece como texto", async ({ page }) => {
    const erros = vigiar(page);
    const v = vots[0];
    await page.route(`**/data/v/${v.id}.json`, async (r) => {
      const x = dados(`v/${v.id}.json`);
      x.descricao = '<img src=x onerror="alert(1)">Votação';
      await r.fulfill({ json: x });
    });
    await page.goto(`./#/v/${v.id}`);
    await expect(page.locator("main")).toContainText('<img src=x onerror="alert(1)">');
    expect(await page.locator("main img[src='x']").count()).toBe(0);
    expect(erros).toEqual([]);
  });
});

test.describe("caos no navegador", () => {
  test("campanha: arquivo que não carrega avisa o erro; quem não tem candidatura achada vê isso", async ({ page }) => {
    vigiar(page);
    const perfis: string[] = dados("campanha-perfis.json").perfis;
    await page.route("**/data/p/campanha/dep-1000.json", (r) => r.abort("failed"));
    await page.goto("./#/p/dep-1000?aba=campanha");
    await expect(page.locator("main")).toContainText("Não conseguimos carregar as contas de campanha agora");
    const sem = dados("politicos.json").find((p: { id: string }) => !perfis.includes(p.id));
    await page.goto(`./#/p/${sem.id}?aba=campanha`);
    await expect(page.locator("main")).toContainText(`Não achamos nas contas do TSE (2018, 2022 e 2026) uma candidatura de ${sem.nome}`);
  });

  const p = () => pols[1];

  test("arquivo que não carrega mostra aviso, não tela em branco", async ({ page }) => {
    vigiar(page);
    await page.route(`**/data/p/${p().id}.json`, (r) => r.abort("failed"));
    await page.goto(`./#/p/${p().id}`);
    await expect(page.locator("main")).toContainText("Não foi possível carregar");
    await expect(page.getByRole("navigation", { name: "Principal" })).toBeVisible();
  });

  test("JSON cortado no meio mostra aviso", async ({ page }) => {
    vigiar(page);
    await page.route(`**/data/p/${p().id}.json`, (r) => r.fulfill({ status: 200, contentType: "application/json", body: '{"id":"dep' }));
    await page.goto(`./#/p/${p().id}`);
    await expect(page.locator("main")).toContainText("Não foi possível carregar");
  });

  test("formato inesperado não derruba o site", async ({ page }) => {
    vigiar(page);
    await page.route(`**/data/p/${p().id}.json`, (r) => r.fulfill({ json: { id: p().id, nome: "X", anos: null, votos: "?" } }));
    await page.goto(`./#/p/${p().id}`);
    await expect(page.locator("main")).toContainText(/Não foi possível|Não há gastos/);
    // o menu continua funcionando depois do erro
    await page.getByRole("link", { name: "Votações" }).click();
    await expect(page.locator("main")).not.toContainText("Não foi possível mostrar");
  });

  test("servidor lento: mostra Carregando e depois o conteúdo", async ({ page }) => {
    vigiar(page);
    await page.route(`**/data/v/${vots[1].id}.json`, async (r) => { await new Promise((ok) => setTimeout(ok, 2500)); await r.continue(); });
    await page.goto(`./#/v/${vots[1].id}`);
    await expect(page.locator("main")).toContainText("Carregando");
    await expect(page.locator("main")).toContainText(`Sim ${vots[1].sim}`, { timeout: 10_000 });
  });

  test("avisos da coleta aparecem na página inicial", async ({ page }) => {
    vigiar(page);
    await page.route("**/data/meta.json", (r) => r.fulfill({ json: { ...meta, avisos: ["Votações do Senado: a API oficial não respondeu para 03/2025"] } }));
    await page.goto("./");
    await expect(page.getByRole("note").first()).toContainText("Dados incompletos");
    await expect(page.getByRole("note").first()).toContainText("03/2025");
    await expect(page.getByRole("note").first()).toContainText("a cada 2 horas");
  });

  test("macaco do caos: falhas aleatórias em todos os dados", async ({ page }) => {
    let semente = 42;
    const aleatorio = () => ((semente = (semente * 1103515245 + 12345) % 2 ** 31) / 2 ** 31);
    const erros: string[] = [];
    page.on("pageerror", (e) => erros.push(e.message));
    await page.route("**/data/**", async (r: Route) => {
      const x = aleatorio();
      if (x < 0.15) return r.abort("failed");
      if (x < 0.25) return r.fulfill({ status: 500, body: "erro" });
      if (x < 0.32) return r.fulfill({ status: 200, contentType: "application/json", body: "{" });
      if (x < 0.4) await new Promise((ok) => setTimeout(ok, 400));
      return r.continue();
    });
    const rotas = ["", "#/politicos", `#/p/${pols[0].id}`, `#/p/${pols[2].id}?aba=votos`, "#/empresas", `#/e/${empresas[0].cnpj}`,
      "#/votacoes", "#/votacoes/ja-votadas", `#/v/${vots[0].id}`, "#/partidos", "#/emendas"];
    for (const rota of rotas) {
      await page.goto(`./${rota}`);
      await page.waitForTimeout(600);
      await expect(page.locator("header.top")).toBeVisible();
      expect((await page.locator("main").innerText()).trim().length, rota).toBeGreaterThan(0);
    }
    expect(erros).toEqual([]);
  });
});

/* Selo de verificação: o site só diz "conferido" quando o verificacao.json diz, e mostra as diferenças com o link */
test.describe("verificação independente", () => {
  const secao = (status: string, conferidos: number, divergentes: number) => ({
    titulo: "Seção", status, checagens: [], hoje: { conferidos, divergentes },
    acumulado: { conferidos, divergentes, desde: "2026-10-27", dias: 1, certos_min: conferidos ? 0.9 : null },
  });
  const verif = {
    gerado_em: "2026-10-27T10:00:00+00:00", data: "2026-10-27", confianca: 0.95, dias_mes_fechado: 60, dias_historico: 90,
    para_99_99: 29956,
    secoes: { cota: { ...secao("divergente", 30, 1), titulo: "Gastos da cota parlamentar" },
              votacoes: { ...secao("conferido", 5000, 0), titulo: "Votações" },
              empresas: { ...secao("nao_conferido", 0, 0), titulo: "Empresas e donos" } },
    checagens: [{ id: "cota_senado_ano", secao: "cota", titulo: "Total do ano de cada senador", como: "Conferimos com o total oficial.",
                  fonte: "https://adm.senado.gov.br/adm-dadosabertos/swagger-ui/index.html", status: "divergente", conferidos: 30,
                  divergentes: 1, nao_conferidos: 0, motivo: "",
                  divergencias: [{ o_que: "Senadora Exemplo, 2025", site: 554231.25, oficial: 553498.45,
                                   fonte: "https://adm.senado.gov.br/adm-dadosabertos/api/v1/senadores/1/recursos-utilizados?ano=2025" }],
                  exemplos: [] }],
  };

  test("cada seção mostra o selo certo e a página explica as diferenças", async ({ page }) => {
    const erros = vigiar(page);
    await page.route("**/data/verificacao.json", (r) => r.fulfill({ json: verif }));
    await page.goto("./#/votacoes/ja-votadas");
    await expect(page.locator(".selo-conferido")).toContainText("Conferido com uma segunda fonte oficial");
    await page.goto("./#/politicos");
    await expect(page.locator(".selo-divergente")).toContainText("Diferença encontrada");
    await page.goto("./#/empresas");
    await expect(page.locator(".selo-nao_conferido")).toContainText("Não conferido");
    await expect(page.locator(".selo-conferido")).toHaveCount(0);
    await page.goto("./#/verificacao");
    await expect(page.locator("main")).toContainText("Senadora Exemplo, 2025");
    await expect(page.locator("main a[href*='recursos-utilizados']")).toHaveCount(1);
    expect(erros).toEqual([]);
  });

  test("avisos e selos ficam no fim da página, depois dos números", async ({ page }) => {
    const erros = vigiar(page);
    await page.route("**/data/verificacao.json", (r) => r.fulfill({ json: verif }));
    await page.route("**/data/meta.json", (r) => r.fulfill({ json: { ...meta, avisos: ["Votações do Senado: a API oficial não respondeu para 03/2025"] } }));
    const noFim = () => page.evaluate(() => {
      const fim = document.querySelector("[data-testid=avisos-fim]");
      if (!fim) return false;
      const resto = [...document.querySelectorAll("main section, main h1, main .grid")].filter((x) => !fim.contains(x));
      return resto.length > 0 && resto.every((x) => !!(x.compareDocumentPosition(fim) & Node.DOCUMENT_POSITION_FOLLOWING));
    });
    for (const rota of ["", "#/politicos", `#/p/${pols[0].id}`, "#/votacoes/ja-votadas", `#/v/${vots[0].id}`, "#/empresas", `#/e/${empresas[0].cnpj}`]) {
      await page.goto(`./${rota}`);
      await expect(page.locator("[data-testid=avisos-fim] .selo, [data-testid=avisos-fim] .selos").first()).toBeVisible();
      expect(await noFim(), rota).toBe(true);
    }
    await page.goto("./");
    await expect(page.locator("[data-testid=avisos-fim]")).toContainText("Dados incompletos");
    expect(erros).toEqual([]);
  });

  test("perfil: média da Casa ao lado dos números, o que falta e o link para avisar um erro", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols.find((x) => x.casa === "camara")!;
    const mc = meta.medias_casa.anos[ANO].camara;
    await page.goto(`./#/p/${p.id}`);
    const medias = page.locator("[data-testid=media-casa]");
    await expect(medias.first()).toBeVisible();
    // A média do custo vem do meta.json, com quantos deputados entraram na conta
    await expect(page.locator("main")).toContainText(`Média de ${mc.custo_total.n} deputados com nota da cota`);
    await expect(page.locator("[data-testid=fonte-gastos]")).toContainText("Dados coletados em");
    // Quadro do que falta: abre e mostra os quatro tipos de linha possíveis
    const quadro = page.locator("[data-testid=o-que-falta]");
    await quadro.locator("summary").click();
    await expect(quadro).toContainText("Está aqui");
    await expect(quadro).toContainText("Ainda não trazemos");
    // Avisar erro: formulário do GitHub com a página e o nome já preenchidos
    const link = page.locator("[data-testid=avisar-erro] a", { hasText: "Avise aqui" });
    const u = new URL((await link.getAttribute("href"))!);
    expect(u.searchParams.get("template")).toBe("erro-nos-dados.yml");
    expect(u.searchParams.get("title")).toContain(p.nome);
    expect(u.searchParams.get("pagina")).toContain(`#/p/${p.id}`);
    await expect(page.locator("[data-testid=avisar-erro]")).toContainText("direito de resposta");
    // Votos: rótulo exato (Plenário) e a média da Casa
    await page.goto(`./#/p/${p.id}?aba=votos`);
    await expect(page.locator("main")).toContainText("votos nominais no Plenário da Câmara");
    await expect(page.locator("main")).toContainText("Votou como a maioria do partido");
    // Páginas sem perfil também têm o link, sem o direito de resposta
    await page.goto("./#/empresas");
    await expect(page.locator("[data-testid=avisar-erro]")).toContainText("Avise aqui");
    expect(erros).toEqual([]);
  });

  test("número em revisão mostra o número oficial na página e o motivo na verificação", async ({ page }) => {
    const erros = vigiar(page);
    const p = pols[0];
    const v2 = {
      ...verif,
      motivos: { senado_sem_tipo: { titulo: "Notas do Senado sem tipo de despesa", explica: "O total oficial não soma.", decisao: "O site usa o total oficial.", corrigido: true },
                 sem_motivo: { titulo: "Diferença ainda sem motivo conhecido", explica: "Não sabemos.", decisao: "Em revisão.", corrigido: false } },
      checagens: [{ ...verif.checagens[0], divergencias: [
        { o_que: `${p.nome}, 2025`, politico: p.id, site: 1000, oficial: 900, motivo: null, fonte: "https://adm.senado.gov.br/x" },
        { o_que: "Outra, 2025", politico: "sen-0", site: 1000, oficial: 900, motivo: "senado_sem_tipo", fonte: "https://adm.senado.gov.br/y" }] }],
    };
    await page.route("**/data/verificacao.json", (r) => r.fulfill({ json: v2 }));
    await page.goto(`./#/p/${p.id}`);
    const nota = page.locator("[data-testid=avisos-fim] [data-testid=em-revisao]");
    await expect(nota).toContainText("Número em revisão");
    await expect(nota).toContainText("900,00");
    await page.goto("./#/verificacao");
    await expect(page.locator("[data-motivo=sem_motivo]")).toContainText("Em revisão");
    await expect(page.locator("[data-motivo=senado_sem_tipo]")).toContainText("Notas do Senado sem tipo de despesa");
    await expect(page.locator("#motivo-senado_sem_tipo")).toContainText("Já corrigido no site");
    expect(erros).toEqual([]);
  });

  test("sem o arquivo de verificação, nenhum selo aparece (nunca 'conferido' por engano)", async ({ page }) => {
    await page.route("**/data/verificacao.json", (r) => r.fulfill({ status: 404, body: "" }));
    await page.goto("./#/votacoes/ja-votadas");
    await expect(page.locator("h1")).toBeVisible();
    await expect(page.locator(".selo")).toHaveCount(0);
  });
});

// Legenda do gráfico "Da esquerda à direita" quebrava os nomes letra a letra ("Esque/rda") e a página passava da
// tela em celulares de 320px. Confere que nenhuma palavra da legenda quebra no meio e que não há rolagem de lado.
test("formatação: legenda das partes sem palavra cortada e página sem rolagem de lado", async ({ page }) => {
  for (const rota of ["#/politicos", "#/empresas", "#/partidos"]) {
    await page.goto(rota);
    await expect(page.locator(".compo-leg").first()).toBeVisible();
    const cortadas = await page.$$eval(".compo-nome", (els) => els.flatMap((el) => {
      const n = el.firstChild; if (!n || !n.textContent) return [];
      const out: string[] = []; const re = /[^\s-]{3,}/g; let m;
      while ((m = re.exec(n.textContent))) {
        const r = document.createRange(); r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
        const rs = [...r.getClientRects()].filter((x) => x.width > 0.5);
        if (rs.length > 1 && Math.abs(rs[0].top - rs[rs.length - 1].top) > 2) out.push(m[0]);
      }
      return out;
    }));
    expect(cortadas, rota).toEqual([]);
    const sobra = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
    expect(sobra, rota).toBeLessThanOrEqual(1);
  }
});

test("menu principal: todas as abas à vista, do celular pequeno ao monitor grande", async ({ page }) => {
  await page.goto("./");
  await expect(page.locator("nav.nav a").first()).toBeVisible();
  await abasAVista(page, "nav.nav", "a");
  await abasAVista(page, "nav.projetos", "a");
  // Abas de cada seção (as páginas dela), com a mesma regra
  for (const rota of ["#/politicos", "#/votacoes", "#/dinheiro", "#/corrupcao"]) {
    await page.goto(`./${rota}`);
    await abasAVista(page, ".abas-secao [role=tablist]", "[role=tab]");
  }
});
