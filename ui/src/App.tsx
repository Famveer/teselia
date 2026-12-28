// UI de Teselia: entrada con token, máquina, armar y desplegar (Builder), progreso y uso (Progress) y la lista de
// despliegues (Deployments). Todo va por la API, igual que la CLI.
import { ActionIcon, AppShell, Badge, Button, Card, Container, Grid, Group, PasswordInput, Select, Stack, Text,
         Title, Tooltip, useMantineColorScheme } from "@mantine/core";
import { notifications } from "@mantine/notifications";
import { FormEvent, useEffect, useMemo, useState } from "react";
import { Api, Component, Detail, Hardware, Unauthorized, User } from "./api";
import Builder, { Loaded } from "./Builder";
import Deployments, { Progress } from "./Deployments";
import { LANGUAGES, useI18n } from "./i18n";

export function fail(error: unknown) {
  if (!(error instanceof Unauthorized)) notifications.show({ color: "red", message: (error as Error).message });
}

export default function App() {
  const { t, lang, setLang } = useI18n();
  const [token, setToken] = useState(() => localStorage.getItem("teselia-token") || "");
  const [session, setSession] = useState<{ user: User; hardware: Hardware; catalog: Component[] } | null>(null);
  const [follow, setFollow] = useState<{ name: string; at: number } | null>(null);
  const [loaded, setLoaded] = useState<Loaded | null>(null);
  const [refresh, setRefresh] = useState(0);
  const logout = () => {
    localStorage.removeItem("teselia-token");
    setToken("");
    setSession(null);
    setFollow(null);
  };
  const api = useMemo(() => new Api(token, lang, logout), [token, lang]);

  const start = async (value: string) => {
    const probe = new Api(value, lang, () => {});
    const [hardware, catalog, user] = await Promise.all([probe.get<Hardware>("/api/hardware"),
      probe.get<Component[]>("/api/catalog"), probe.get<User>("/api/me")]);
    localStorage.setItem("teselia-token", value);
    setToken(value);
    setSession({ user, hardware, catalog });
  };
  useEffect(() => { if (token) start(token).catch(logout); }, []);
  // El catálogo viene traducido según el idioma: al cambiarlo, se vuelve a pedir
  useEffect(() => {
    if (session) api.get<Component[]>("/api/catalog").then((catalog) => setSession((s) => s && { ...s, catalog })).catch(fail);
  }, [lang]);

  const followName = (name: string) => {
    setFollow({ name, at: Date.now() });
    setRefresh((n) => n + 1);
  };
  const edit = async (name: string) => {
    try {
      const detail = await api.get<Detail>(`/api/deployments/${name}`);
      setLoaded({ name, at: Date.now(), selected: Object.keys(detail.components),
                  values: Object.fromEntries(Object.entries(detail.components).map(([c, s]) => [c, { ...s.params }])) });
    } catch (error) { fail(error); }
  };

  if (!session) return <Login onLogin={start} />;
  return (
    <AppShell header={{ height: 60 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <Title order={3}>Teselia</Title>
            <Text size="xs" c="dimmed" visibleFrom="md" lineClamp={1}>{hardwareText(session.hardware, t)}</Text>
          </Group>
          <Group gap="xs" wrap="nowrap">
            <Badge variant="light">{session.user.name}{session.user.admin ? " · admin" : ""}</Badge>
            <Select size="xs" w={120} data={LANGUAGES} value={lang} onChange={(v) => v && setLang(v)}
                    allowDeselect={false} aria-label={t("language")} />
            <ColorScheme />
            <Button size="xs" variant="default" onClick={logout}>{t("logout")}</Button>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Main>
        <Grid gap="md">
          <Grid.Col span={{ base: 12, lg: 7 }}>
            <Builder api={api} catalog={session.catalog} user={session.user} loaded={loaded} onDeploy={followName} />
          </Grid.Col>
          <Grid.Col span={{ base: 12, lg: 5 }}>
            <Stack gap="md">
              {follow && <Progress key={`${follow.name}-${follow.at}`} api={api} name={follow.name}
                                   onDone={() => setRefresh((n) => n + 1)} />}
              <Deployments api={api} admin={session.user.admin} refresh={refresh} onFollow={followName}
                           onEdit={edit} />
            </Stack>
          </Grid.Col>
        </Grid>
      </AppShell.Main>
    </AppShell>
  );
}

function Login({ onLogin }: { onLogin: (token: string) => Promise<void> }) {
  const { t, lang, setLang } = useI18n();
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try { await onLogin(value.trim()); } catch (err) {
      setError(err instanceof Unauthorized ? t("invalidToken") : (err as Error).message);
    }
    setBusy(false);
  };
  return (
    <Container size={460} py={80}>
      <Card withBorder padding="xl">
        <form onSubmit={submit}>
          <Stack>
            <Group justify="space-between">
              <Title order={2}>Teselia</Title>
              <Select size="xs" w={120} data={LANGUAGES} value={lang} onChange={(v) => v && setLang(v)}
                      allowDeselect={false} aria-label={t("language")} />
            </Group>
            <Text size="sm" c="dimmed">{t("loginHelp")}</Text>
            <PasswordInput label={t("token")} value={value} onChange={(e) => setValue(e.currentTarget.value)}
                           error={error || undefined} autoFocus autoComplete="off" />
            <Button type="submit" loading={busy} disabled={!value.trim()}>{t("login")}</Button>
          </Stack>
        </form>
      </Card>
    </Container>
  );
}

function ColorScheme() {
  const { colorScheme, setColorScheme } = useMantineColorScheme();
  const { t } = useI18n();
  const dark = colorScheme === "dark";
  return (
    <Tooltip label={t(dark ? "lightMode" : "darkMode")}>
      <ActionIcon variant="default" size="lg" onClick={() => setColorScheme(dark ? "light" : "dark")}
                  aria-label={t(dark ? "lightMode" : "darkMode")}>{dark ? "☀" : "☾"}</ActionIcon>
    </Tooltip>
  );
}

function hardwareText(h: Hardware, t: (k: string, v?: Record<string, unknown>) => string): string {
  const gb = (n: number) => `${n.toFixed(1)} GB`;
  const gpus = h.gpus.map((g) => t("gpuFree", { name: g.name, free: gb(g.vram_free_gb), total: gb(g.vram_total_gb) }));
  return [t("cpuThreads", { cpu: h.cpu, threads: h.cpus }),
          t("ramFree", { free: gb(h.ram_free_gb), total: gb(h.ram_total_gb) }),
          ...(gpus.length ? gpus : [t("noGpu")]), h.driver && `driver ${h.driver} · CUDA ${h.cuda}`]
    .filter(Boolean).join("  ·  ");
}
