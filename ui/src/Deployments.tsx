// Progreso de un despliegue (log en vivo, uso de cada servicio cada 5 s y la ficha de conexión) y la lista de
// despliegues con sus acciones.
import { Alert, Badge, Button, Card, Code, CopyButton, Group, Modal, ScrollArea, Stack, Table, Text,
         Title } from "@mantine/core";
import { useEffect, useRef, useState } from "react";
import { Api, Deployment, Metrics, size } from "./api";
import { fail } from "./App";
import { useI18n } from "./i18n";

const COLORS: Record<string, string> = { running: "green", error: "red", deploying: "yellow", destroying: "yellow",
                                         stopped: "gray" };

function Status({ status }: { status: string }) {
  const { t } = useI18n();
  return <Badge color={COLORS[status] || "gray"} variant="light">{t(`status.${status}`)}</Badge>;
}

export function Progress({ api, name, onDone }: { api: Api; name: string; onDone: () => void }) {
  const { t } = useI18n();
  const [log, setLog] = useState<string[]>([]);
  const [status, setStatus] = useState<{ status: string; message?: string } | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [outputs, setOutputs] = useState<Record<string, string> | null>(null);
  const viewport = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined, last: string | undefined;
    const usage = () => api.get<Metrics>(`/api/deployments/${name}/metrics`).then(setMetrics)
      .catch(() => clearInterval(timer));
    (async () => {
      // Si la conexión se corta (p. ej. el gateway recarga sus rutas al desplegar), se retoma desde el último log
      let after = 0;
      for (let attempt = 0; ; attempt++) {
        try {
          await api.events(name, controller.signal, (event, data) => {
            attempt = 0;
            if (event === "log") {
              after = data.id;
              setLog((l) => [...l, data.message]);
            } else {
              setStatus(data);
              last = data.status;
            }
          }, after);
          break;
        } catch (err) {
          // Solo los cortes de red (TypeError) se reintentan; un error de la API se muestra
          if ((err as Error).name === "AbortError") return;
          if (!(err instanceof TypeError) || attempt >= 10) {
            fail(err);
            return;
          }
          await new Promise((resolve) => setTimeout(resolve, 1000));
          if (controller.signal.aborted) return;
        }
      }
      onDone();
      if (!last || last === "deleted") return;
      await usage();
      if (last !== "running") return;
      timer = window.setInterval(usage, 5000);
      api.get<Record<string, string>>(`/api/deployments/${name}/outputs`).then(setOutputs).catch(fail);
    })();
    return () => {
      controller.abort();
      clearInterval(timer);
    };
  }, [name]);

  useEffect(() => { viewport.current?.scrollTo({ top: viewport.current.scrollHeight }); }, [log]);

  const env = outputs ? Object.entries(outputs).map(([k, v]) => `${k}=${v}`).join("\n") : "";
  const download = () => {
    const link = document.createElement("a");
    link.href = URL.createObjectURL(new Blob([env + "\n"], { type: "text/plain" }));
    link.download = `${name}.env`;
    link.click();
    URL.revokeObjectURL(link.href);
  };

  return (
    <Card withBorder>
      <Group justify="space-between" mb="sm">
        <Title order={4}>{name}</Title>
        {status && <Status status={status.status} />}
      </Group>
      {status?.message && <Alert color="red" variant="light" mb="sm">{status.message}</Alert>}
      <ScrollArea h={220} viewportRef={viewport} type="auto"
                  style={{ background: "#111827", borderRadius: 6 }}>
        <Text component="pre" size="xs" c="gray.3" p="sm" m={0} style={{ whiteSpace: "pre-wrap" }}>
          {log.join("\n") || t("waiting")}
        </Text>
      </ScrollArea>

      {metrics && (
        <Stack gap={6} mt="md">
          <Group gap="xs"><Text fw={600} size="sm">{t("usageNow")}</Text>
            <Text size="xs" c="dimmed">{t("every5s")}</Text></Group>
          <Table.ScrollContainer minWidth={480}>
            <Table fz="xs" verticalSpacing={4}>
              <Table.Thead>
                <Table.Tr>{["service", "state", "CPU", "ramLimit", "VRAM", "restarts"].map((h) =>
                  <Table.Th key={h}>{h === h.toUpperCase() ? h : t(h)}</Table.Th>)}</Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {metrics.services.map((s) => {
                  const est = (key: "ram_gb" | "vram_gb") => s.estimate && s.estimate[key]
                    ? ` (${t("est")} ${size(s.estimate[key])})` : "";
                  return (
                    <Table.Tr key={s.service}>
                      <Table.Td>{s.service}</Table.Td>
                      <Table.Td>{s.state ? `${s.state}${s.health ? ` (${s.health})` : ""}` : t("notRunning")}</Table.Td>
                      <Table.Td>{s.cpu == null ? "—" : `${Math.round(s.cpu)}%`}</Table.Td>
                      <Table.Td>{s.ram_gb == null ? "—" : size(s.ram_gb) + (s.limit_gb ? ` / ${size(s.limit_gb)}` : "")
                        + est("ram_gb")}</Table.Td>
                      <Table.Td>{s.vram_gb ? size(s.vram_gb) + est("vram_gb") : "—"}</Table.Td>
                      <Table.Td c={s.oom ? "red" : undefined}>{s.restarts == null ? "—"
                        : `${s.restarts}${s.oom ? ` (${t("memory")})` : ""}`}</Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
          {metrics.warnings.map((w) => <Alert key={w} color="yellow" variant="light" p="xs">⚠ {w}</Alert>)}
        </Stack>
      )}

      {outputs && (
        <Stack gap={6} mt="md">
          <Text fw={600} size="sm">{t("connectionSheet")}</Text>
          <Table fz="xs" verticalSpacing={4}>
            <Table.Tbody>
              {Object.entries(outputs).map(([k, v]) => (
                <Table.Tr key={k}><Table.Td>{k}</Table.Td>
                  <Table.Td><Code style={{ wordBreak: "break-all" }}>{v}</Code></Table.Td></Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Group gap="xs">
            <CopyButton value={env}>{({ copied, copy }) =>
              <Button size="xs" variant="light" onClick={copy}>{t(copied ? "copied" : "copy")}</Button>}</CopyButton>
            <Button size="xs" variant="default" onClick={download}>{t("downloadEnv")}</Button>
          </Group>
        </Stack>
      )}
    </Card>
  );
}

export default function Deployments({ api, admin, refresh, onFollow, onEdit }:
    { api: Api; admin: boolean; refresh: number; onFollow: (name: string) => void; onEdit: (name: string) => void }) {
  const { t } = useI18n();
  const [list, setList] = useState<Deployment[]>([]);
  const [removing, setRemoving] = useState<string | null>(null);
  const load = () => api.get<Deployment[]>("/api/deployments").then(setList).catch(() => {});

  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [api, refresh]);

  const destroy = async (name: string, purge: boolean) => {
    setRemoving(null);
    try {
      await api.send("DELETE", `/api/deployments/${name}?purge=${purge}`);
      onFollow(name);
    } catch (err) { fail(err); }
    load();
  };

  return (
    <Card withBorder>
      <Title order={4} mb={4}>{t("deployments")}</Title>
      <Text size="xs" c="dimmed" mb="sm">{t("actionsHelp")}</Text>
      {!list.length && <Text size="sm" c="dimmed">{t("none")}</Text>}
      <Stack gap="xs">
        {list.map((d) => (
          <Card key={d.name} withBorder padding="sm">
            <Group justify="space-between" align="flex-start" wrap="nowrap">
              <div style={{ minWidth: 0 }}>
                <Group gap="xs"><Text fw={600}>{d.name}</Text><Status status={d.status} /></Group>
                <Text size="xs" c="dimmed">{d.components.join(", ")}</Text>
                {admin && <Text size="xs" c="dimmed">{t("owner", { name: d.owner || "admin" })}</Text>}
                {d.message && <Text size="xs" c="red">{d.message}</Text>}
              </div>
            </Group>
            <Group gap={6} mt="xs">
              <Button size="compact-xs" variant="light" onClick={() => onFollow(d.name)}>{t("progress")}</Button>
              <Button size="compact-xs" variant="default" onClick={() => onEdit(d.name)}>{t("change")}</Button>
              <Button size="compact-xs" variant="default" disabled={d.status === "stopped"}
                      onClick={() => destroy(d.name, false)}>{t("stop")}</Button>
              <Button size="compact-xs" color="red" variant="light" onClick={() => setRemoving(d.name)}>
                {t("delete")}</Button>
            </Group>
          </Card>
        ))}
      </Stack>
      <Modal opened={!!removing} onClose={() => setRemoving(null)} title={t("deleteTitle", { name: removing })} centered>
        <Text size="sm" mb="md">{t("deleteConfirm")}</Text>
        <Group justify="flex-end">
          <Button variant="default" onClick={() => setRemoving(null)}>{t("cancel")}</Button>
          <Button color="red" onClick={() => removing && destroy(removing, true)}>{t("delete")}</Button>
        </Group>
      </Modal>
    </Card>
  );
}
