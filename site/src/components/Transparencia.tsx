import { Accordion, Anchor, Badge, Card, Group, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { dataBR, linkSeguro } from "../data";
import { useRep } from "./BuscaCidade";

/* Nota de transparência dos portais (PNTP: Atricon e Tribunais de Contas), lida de data/representantes/t/
   (etl/sa_etl/transparencia.py). Usada no Quem me representa (cidade e estado) e na página da cidade do Minas Nossa.
   A nota que o próprio órgão se deu e não foi conferida pelo tribunal aparece sempre marcada como tal. */

export interface OrgaoPNTP {
  nome: string; poder: string; indice: number; nivel: string; fase: "autoavaliacao" | "validacao" | "revisao";
  conferida: boolean; indice_autoavaliacao: number | null; essenciais: number | null; site: string;
}
type Media = { media: number | null; n: number; conferidas: number };
interface CicloBase { ano: number; arquivo: string; atualizado: string; cartilha: string }
export interface TransparenciaCidade {
  ue: string; nome: string; uf: string; fonte: { pagina: string };
  ciclos: (CicloBase & { prefeitura: OrgaoPNTP | null; camara: OrgaoPNTP | null })[];
}
export interface TransparenciaUF {
  uf: string; fonte: { pagina: string };
  ciclos: (CicloBase & { orgaos: OrgaoPNTP[]; media_uf: { prefeitura?: Media; camara?: Media };
    media_brasil: { prefeitura: Media; camara: Media } })[];
}

const COR: Record<string, string> = {
  Diamante: "blue", Ouro: "yellow", Prata: "gray", Elevado: "teal", "Intermediário": "orange", "Básico": "red", Inicial: "red", Inexistente: "dark",
};
const nota = (x: number | null | undefined) => (x == null ? "—" : x.toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 }));
const FASE: Record<OrgaoPNTP["fase"], string> = {
  revisao: "conferida pelo Tribunal de Contas (revisão)", validacao: "conferida pelo Tribunal de Contas", autoavaliacao: "não conferida pelo tribunal",
};

function Selo({ o }: { o: OrgaoPNTP }) {
  return o.conferida
    ? <Badge variant="light" color="green" title={FASE[o.fase]}>Conferida pelo Tribunal de Contas</Badge>
    : <Badge variant="light" color="yellow" title="Nota que o próprio órgão se deu; o Tribunal de Contas ainda não conferiu">Só autoavaliação, não conferida</Badge>;
}

function CartaoNota({ titulo, o, media, uf, ano }: { titulo: string; o: OrgaoPNTP | null; media?: Media; uf: string; ano: number }) {
  return (
    <Card withBorder radius="md" padding="md" data-testid="nota-transparencia">
      <Stack gap={6}>
        <Text size="sm" c="dimmed">{titulo}</Text>
        {o ? <>
          <Group gap="xs" align="baseline">
            <Text fz={32} fw={700} className="num" lh={1}>{nota(o.indice)}</Text>
            <Text size="sm" c="dimmed">de 100</Text>
            <Badge variant="filled" color={COR[o.nivel] || "gray"}>{o.nivel}</Badge>
          </Group>
          <Group gap="xs"><Selo o={o} /></Group>
          {o.conferida && o.indice_autoavaliacao != null && Math.abs(o.indice_autoavaliacao - o.indice) >= 0.1 && (
            <Text size="sm">O próprio órgão se deu {nota(o.indice_autoavaliacao)}; o tribunal conferiu e a nota ficou {nota(o.indice)}.</Text>
          )}
          {!o.conferida && <Text size="sm">É a nota que o próprio órgão se deu em {ano}. O Tribunal de Contas não conferiu.</Text>}
          {media?.media != null && <Text size="sm" c="dimmed">Média das {titulo.toLowerCase().startsWith("prefeitura") ? "prefeituras" : "câmaras"} de {uf}: {nota(media.media)} ({media.n} avaliadas, {media.conferidas} delas conferidas pelo tribunal)</Text>}
          {linkSeguro(o.site) && <Anchor size="sm" href={linkSeguro(o.site)} target="_blank" rel="noreferrer">Abrir o portal de transparência ↗</Anchor>}
        </> : <Text size="sm">Não foi avaliada no ciclo {ano}.</Text>}
      </Stack>
    </Card>
  );
}

function Fonte({ c, pagina }: { c: CicloBase; pagina: string }) {
  return (
    <Text size="sm" c="dimmed">
      Fonte: <Anchor inherit href={linkSeguro(pagina)} target="_blank" rel="noreferrer">Programa Nacional de Transparência Pública (Atricon e Tribunais de Contas)</Anchor>,{" "}
      <Anchor inherit href={linkSeguro(c.arquivo)} target="_blank" rel="noreferrer">base do ciclo {c.ano}</Anchor>{c.atualizado && <>, publicada em {dataBR(c.atualizado)}</>}.
      {c.cartilha && <> <Anchor inherit href={linkSeguro(c.cartilha)} target="_blank" rel="noreferrer">Como a nota é calculada (cartilha)</Anchor>.</>}
    </Text>
  );
}

const EXPLICA = "Os Tribunais de Contas avaliam, todo ano, se o portal de transparência mostra o que a lei manda: receitas, gastos, salários, " +
  "licitações, contratos, obras e como pedir informação. A nota vai de 0 a 100. Primeiro o próprio órgão se avalia; depois o tribunal confere.";

/** Prefeitura e câmara de uma cidade (código do TSE), com as notas dos anos anteriores recolhidas. */
export function TransparenciaCidadeSecao({ ue, nome }: { ue: string; nome: string }) {
  const { data: t } = useRep<TransparenciaCidade>(/^\d{4,6}$/.test(ue) ? `t/${ue}.json` : null);
  const { data: u } = useRep<TransparenciaUF>(t ? `t/uf/${t.uf}.json` : null);
  if (!t || !t.ciclos.length) return null;
  const [c, ...antes] = t.ciclos;
  const m = u?.ciclos.find((x) => x.ano === c.ano)?.media_uf;
  return (
    <section data-testid="transparencia-cidade">
      <Title order={2}>Transparência da prefeitura e da Câmara de {nome}</Title>
      <Text size="sm" c="dimmed" mb="sm">{EXPLICA}</Text>
      <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="sm">
        <CartaoNota titulo={`Prefeitura · ${c.ano}`} o={c.prefeitura} media={m?.prefeitura} uf={t.uf} ano={c.ano} />
        <CartaoNota titulo={`Câmara Municipal · ${c.ano}`} o={c.camara} media={m?.camara} uf={t.uf} ano={c.ano} />
      </SimpleGrid>
      {antes.length > 0 && (
        <Accordion chevronPosition="right" mt="xs">
          <Accordion.Item value="anos" style={{ borderBottom: 0 }}>
            <Accordion.Control px={0}><Text span fw={700}>Notas dos anos anteriores</Text></Accordion.Control>
            <Accordion.Panel>
              <Table.ScrollContainer minWidth={420}>
                <Table verticalSpacing="xs" fz="sm">
                  <Table.Thead><Table.Tr><Table.Th>Ano</Table.Th><Table.Th>Prefeitura</Table.Th><Table.Th>Câmara</Table.Th></Table.Tr></Table.Thead>
                  <Table.Tbody>
                    {t.ciclos.map((x) => (
                      <Table.Tr key={x.ano}>
                        <Table.Td>{x.ano}</Table.Td>
                        {[x.prefeitura, x.camara].map((o, i) => (
                          <Table.Td key={i}>{o ? <>{nota(o.indice)} <Text span inherit c="dimmed">({o.nivel}{o.conferida ? "" : ", não conferida"})</Text></> : <Text span inherit c="dimmed">não avaliada</Text>}</Table.Td>
                        ))}
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
      )}
      <Fonte c={c} pagina={t.fonte.pagina} />
    </section>
  );
}

/** Órgãos do estado (governo, Assembleia, Tribunal de Justiça, Ministério Público...), recolhidos a um clique. */
export function TransparenciaEstado({ uf, nome }: { uf: string; nome: string }) {
  const { data: u } = useRep<TransparenciaUF>(/^[A-Z]{2}$/.test(uf) ? `t/uf/${uf}.json` : null);
  const c = u?.ciclos[0];
  if (!u || !c || !c.orgaos.length) return null;
  return (
    <Accordion chevronPosition="right" data-testid="transparencia-estado">
      <Accordion.Item value="orgaos" style={{ borderBottom: 0 }}>
        <Accordion.Control px={0}><Text span fw={700}>Nota de transparência dos órgãos de {nome} ({c.ano})</Text></Accordion.Control>
        <Accordion.Panel>
          <Text size="sm" c="dimmed" mb="xs">{EXPLICA}</Text>
          <Table.ScrollContainer minWidth={520}>
            <Table verticalSpacing="xs" fz="sm">
              <Table.Thead><Table.Tr><Table.Th>Órgão</Table.Th><Table.Th ta="right">Nota</Table.Th><Table.Th>Nível</Table.Th><Table.Th>Conferida?</Table.Th></Table.Tr></Table.Thead>
              <Table.Tbody>
                {c.orgaos.map((o) => (
                  <Table.Tr key={o.nome}>
                    <Table.Td>{linkSeguro(o.site) ? <Anchor inherit href={linkSeguro(o.site)} target="_blank" rel="noreferrer">{o.nome}</Anchor> : o.nome}</Table.Td>
                    <Table.Td ta="right" className="num">{nota(o.indice)}</Table.Td>
                    <Table.Td>{o.nivel}</Table.Td>
                    <Table.Td>{o.conferida ? "Sim, pelo Tribunal de Contas" : "Não: nota do próprio órgão"}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
          <Fonte c={c} pagina={u.fonte.pagina} />
        </Accordion.Panel>
      </Accordion.Item>
    </Accordion>
  );
}
