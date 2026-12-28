// Armar un despliegue: nombre, componentes (con sus dependencias), opciones, el plan (dónde corre cada uno, memoria
// y límite) y Desplegar. El plan se pide a la API cada vez que algo cambia (300 ms después).
import { Alert, Badge, Button, Card, Checkbox, Group, Select, SimpleGrid, Stack, Table, Text, TextInput,
         Title } from "@mantine/core";
import { useEffect, useMemo, useState } from "react";
import { Api, Component, Memory, ModelSpec, Plan, User } from "./api";
import { fail } from "./App";
import { useI18n } from "./i18n";

// Un despliegue cargado con Cambiar (sus componentes y opciones); at: para cargar otra vez el mismo
export type Loaded = { name: string; at: number; selected: string[]; values: Record<string, Record<string, string>> };
type Values = Record<string, Record<string, string>>;

const gb = (n: number) => `${n.toFixed(1)} GB`;

export function memoryText(m: Memory): string {
  if (!m) return "?";
  return [m.vram_gb ? `${gb(m.vram_gb)} VRAM` : "", m.ram_gb ? `${gb(m.ram_gb)} RAM` : ""].filter(Boolean)
    .join(" + ") || "—";
}

export default function Builder({ api, catalog, user, loaded, onDeploy }:
    { api: Api; catalog: Component[]; user: User; loaded: Loaded | null; onDeploy: (name: string) => void }) {
  const { t } = useI18n();
  const [name, setName] = useState("demo");
  const [selected, setSelected] = useState<string[]>([]);
  const [values, setValues] = useState<Values>({});
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState("");
  const [build, setBuild] = useState(false);
  const [busy, setBusy] = useState(false);
  const byName = useMemo(() => Object.fromEntries(catalog.map((c) => [c.name, c])), [catalog]);

  useEffect(() => {
    if (!loaded) return;
    setName(loaded.name);
    setSelected(loaded.selected);
    setValues(loaded.values);
  }, [loaded]);

  // Elegidos con sus dependencias (las opcionales, solo si también están elegidas): las opciones que valen
  const planned = useMemo(() => {
    const names = new Set<string>();
    const visit = (n: string) => {
      if (names.has(n) || !byName[n]) return;
      names.add(n);
      byName[n].depends_on.forEach(visit);
      byName[n].optional_depends_on.filter((o) => selected.includes(o)).forEach(visit);
    };
    selected.forEach(visit);
    return names;
  }, [selected, byName]);

  const sets = () => {
    const out: Record<string, string> = {};
    for (const [c, params] of Object.entries(values))
      for (const [param, value] of Object.entries(params))
        if (value !== "" && planned.has(c)) out[`${c}.${param}`] = value;
    return out;
  };

  useEffect(() => {
    if (!selected.length) {
      setPlan(null);
      setError("");
      return;
    }
    const timer = setTimeout(async () => {
      try {
        setPlan(await api.send<Plan>("POST", "/api/plan", { name: name.trim() || "demo", components: selected,
                                                            sets: sets() }));
        setError("");
      } catch (err) { setError((err as Error).message); }
    }, 300);
    return () => clearTimeout(timer);
  }, [selected, values, name]);

  const added = new Set(plan ? plan.added : []);
  const toggle = (c: string) => {
    if (added.has(c)) return;
    setSelected((s) => (s.includes(c) ? s.filter((x) => x !== c) : [...s, c]));
  };
  const setValue = (c: Component, param: string, value: string) => setValues((v) => {
    const next = { ...(v[c.name] || {}), [param]: value };
    // Otro motor: el modelo del anterior no sirve (vuelve el de por defecto del motor nuevo)
    if (c.variant && param === c.variant.param) delete next.model;
    return { ...v, [c.name]: next };
  });

  const fullName = !name.trim() || user.name === "admin" || name.startsWith(`${user.name}-`) ? name.trim()
    : `${user.name}-${name.trim()}`;
  const deploy = async () => {
    setBusy(true);
    try {
      const result = await api.send<{ name: string }>("POST", "/api/deployments",
        { name: name.trim(), components: selected, sets: sets(), build });
      onDeploy(result.name);
    } catch (err) { fail(err); }
    setBusy(false);
  };
  const shown = plan ? plan.components : selected;

  return (
    <Stack gap="md">
      <Card withBorder>
        <Title order={4} mb="sm">{t("newDeployment")}</Title>
        <TextInput label={t("name")} value={name} onChange={(e) => setName(e.currentTarget.value)} maw={360}
                   description={fullName && fullName !== name.trim() ? t("willBeNamed", { name: fullName })
                                                                       : t("nameRules")} />
        <Text fw={600} size="sm" mt="md" mb="xs">{t("components")}</Text>
        <SimpleGrid cols={{ base: 1, sm: 2, md: 3 }} spacing="sm">
          {catalog.map((c) => {
            const on = selected.includes(c.name), dep = added.has(c.name);
            return (
              <Card key={c.name} withBorder padding="sm" onClick={() => toggle(c.name)} title={c.description}
                    style={{ cursor: dep ? "default" : "pointer",
                             borderColor: on || dep ? "var(--mantine-primary-color-filled)" : undefined,
                             borderStyle: dep ? "dashed" : undefined }}>
                <Group gap="xs" wrap="nowrap" align="flex-start">
                  <Checkbox checked={on || dep} disabled={dep} readOnly tabIndex={-1} mt={2} />
                  <div>
                    <Group gap={6}><Text fw={600}>{c.name}</Text>{dep && <Badge size="xs" variant="light">
                      {t("dependency")}</Badge>}</Group>
                    <Text size="xs" c="dimmed">{c.title}</Text>
                    {c.depends_on.length > 0 && <Text size="xs" c="dimmed">
                      {t("needs", { list: c.depends_on.join(", ") })}</Text>}
                    {c.optional_depends_on.length > 0 && <Text size="xs" c="dimmed">
                      {t("usesIfPresent", { list: c.optional_depends_on.join(", ") })}</Text>}
                  </div>
                </Group>
              </Card>
            );
          })}
        </SimpleGrid>
      </Card>

      {shown.length > 0 && (
        <Card withBorder>
          <Title order={4} mb="sm">{t("options")}</Title>
          <Stack gap="md">
            {shown.filter((n) => byName[n]).map((n) => (
              <Options key={n} c={byName[n]} values={values[n] || {}} onChange={setValue} />
            ))}
          </Stack>
        </Card>
      )}

      <Card withBorder>
        <Title order={4} mb="sm">{t("plan")}</Title>
        {!selected.length && <Text c="dimmed" size="sm">{t("pickComponents")}</Text>}
        {error && <Alert color="red" variant="light">{error}</Alert>}
        {plan && !error && <PlanTable plan={plan} />}
        <Group mt="md">
          <Button onClick={deploy} loading={busy} disabled={!plan || !!error || !name.trim()}>{t("deploy")}</Button>
          <Checkbox label={t("rebuild")} checked={build} onChange={(e) => setBuild(e.currentTarget.checked)} />
        </Group>
      </Card>
    </Stack>
  );
}

function Options({ c, values, onChange }:
    { c: Component; values: Record<string, string>; onChange: (c: Component, param: string, value: string) => void }) {
  const { t } = useI18n();
  // Modelos del motor elegido (o del componente), con su memoria por dispositivo
  let models: Record<string, ModelSpec> = c.models || {};
  if (c.variant) {
    const option = values[c.variant.param] || String(c.params[c.variant.param].default);
    models = c.variant.options[option]?.models || {};
  }
  return (
    <div>
      <Text fw={600} size="sm" mb={4}>{c.name}</Text>
      <SimpleGrid cols={{ base: 1, sm: 2, md: 3 }} spacing="sm">
        {Object.entries(c.params).map(([param, spec]) => {
          const value = values[param] || null, set = (v: string | null) => onChange(c, param, v || "");
          const fallback = spec.default !== null && typeof spec.default === "object"
            ? Object.entries(spec.default as Record<string, unknown>).map(([d, v]) => `${d}: ${v}`).join(" · ")
            : String(spec.default ?? "");
          const common = { label: param, description: spec.description, size: "xs" as const };
          if (param === "model" && (c.variant || Object.keys(models).length)) {
            return <Select key={param} {...common} value={value} onChange={set} clearable searchable
                           placeholder={t("defaultByDevice")} data={Object.entries(models).map(([m, s]) => ({
                             value: m, label: `${m} (${(["cpu", "gpu"] as const).filter((d) => s[d])
                               .map((d) => `${d} ~${gb(s[d]!.vram_gb || s[d]!.ram_gb || 0)}`).join(" · ")})` }))} />;
          }
          if (spec.choices) {
            return <Select key={param} {...common} value={value} onChange={set} clearable placeholder={`(${fallback})`}
                           data={spec.choices.map((o) => ({ value: o, label: c.variant && param === c.variant.param
                             ? `${o}: ${c.variant.options[o]?.title ?? o}` : o }))} />;
          }
          return <TextInput key={param} {...common} value={values[param] || ""} placeholder={fallback}
                            onChange={(e) => set(e.currentTarget.value)} />;
        })}
      </SimpleGrid>
    </div>
  );
}

function PlanTable({ plan }: { plan: Plan }) {
  const { t } = useI18n();
  return (
    <Stack gap="xs">
      <Table.ScrollContainer minWidth={560}>
        <Table striped highlightOnHover verticalSpacing={6} fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{t("component")}</Table.Th><Table.Th>{t("where")}</Table.Th>
              <Table.Th>{t("memory")}</Table.Th><Table.Th title={t("limitHelp")}>{t("limit")}</Table.Th>
              <Table.Th>{t("detail")}</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {plan.rows.map((r) => {
              const total = r.name === "total";
              return (
                <Table.Tr key={r.name} fw={total ? 700 : undefined}>
                  <Table.Td>{r.name}</Table.Td><Table.Td>{r.where}</Table.Td><Table.Td>{memoryText(r.memory)}</Table.Td>
                  <Table.Td>{[r.mem_limit_gb && gb(r.mem_limit_gb), r.cpus && `${r.cpus} CPU`].filter(Boolean)
                    .join(" · ") || (total ? "" : t("noLimit"))}</Table.Td>
                  <Table.Td><Text size="xs" c="dimmed">{[r.variant, r.model, r.image].filter(Boolean).join(" · ")}
                  </Text></Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {plan.notes.map((n) => <Text key={n} size="xs" c="dimmed">· {n}</Text>)}
      {plan.warnings.map((w) => <Alert key={w} color="yellow" variant="light" p="xs">⚠ {w}</Alert>)}
      <Text size="xs" c="dimmed">{t("limitHelp")}</Text>
    </Stack>
  );
}
