// Llamadas a la API de Teselia (las mismas rutas que usa la CLI por dentro) y sus tipos

export type Memory = { vram_gb: number; ram_gb: number } | null;
export type Param = { default: unknown; description?: string; choices?: string[] };
export type ModelSpec = { description?: string; cpu?: { ram_gb?: number; vram_gb?: number };
                          gpu?: { ram_gb?: number; vram_gb?: number } };
export type Component = {
  name: string; title: string; description: string; depends_on: string[]; optional_depends_on: string[];
  params: Record<string, Param>; models: Record<string, ModelSpec>;
  variant: { param: string; options: Record<string, { title: string; models: Record<string, ModelSpec> }> } | null;
};
export type Hardware = { cpu: string; cpus: number; ram_total_gb: number; ram_free_gb: number; driver: string | null;
                         cuda: string | null; gpus: { name: string; vram_total_gb: number; vram_free_gb: number }[] };
export type User = { name: string; admin: boolean };
export type PlanRow = { name: string; where: string; memory: Memory; image: string | null; variant: string | null;
                        model: string | null; mem_limit_gb: number | null; cpus: number | null };
export type Plan = { name: string; components: string[]; added: string[]; notes: string[]; rows: PlanRow[];
                     warnings: string[] };
export type Deployment = { name: string; owner: string | null; status: string; message: string; components: string[] };
export type Detail = Deployment & { components: Record<string, { params: Record<string, string> }> };
export type ServiceUsage = { service: string; component: string; estimate: Memory; state: string | null;
                             health: string | null; cpu: number | null; ram_gb: number | null;
                             limit_gb: number | null; vram_gb: number | null; restarts: number | null;
                             oom: boolean | null };
export type Metrics = { services: ServiceUsage[]; warnings: string[] };

export class Unauthorized extends Error {}

export class Api {
  // onUnauthorized: el token dejó de servir (la UI vuelve a pedirlo)
  constructor(public token: string, public lang: string, private onUnauthorized: () => void) {}

  async request(path: string, options: RequestInit = {}): Promise<Response> {
    const response = await fetch(path, { ...options, headers: {
      "Content-Type": "application/json", Authorization: `Bearer ${this.token}`, "Accept-Language": this.lang,
      ...options.headers } });
    if (response.status === 401) {
      this.onUnauthorized();
      throw new Unauthorized();
    }
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail || response.statusText));
    }
    return response;
  }

  async get<T>(path: string): Promise<T> {
    return (await this.request(path)).json();
  }

  async send<T>(method: string, path: string, body?: unknown): Promise<T> {
    const response = await this.request(path, { method, body: body === undefined ? undefined : JSON.stringify(body) });
    return response.status === 204 ? (undefined as T) : response.json();
  }

  // Eventos del despliegue (Server-Sent Events con fetch, para mandar el token): log y status, hasta que termina.
  // after: el id del último log recibido (para retomar sin repetir)
  async events(name: string, signal: AbortSignal, onEvent: (event: string, data: any) => void,
               after = 0): Promise<void> {
    const response = await this.request(`/api/deployments/${name}/events?after=${after}`, { signal });
    const reader = response.body!.getReader(), decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      buffer += decoder.decode(value, { stream: true });
      let cut;
      while ((cut = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        const event = /^event: (.*)$/m.exec(block), data = /^data: (.*)$/m.exec(block);
        if (event && data) onEvent(event[1], JSON.parse(data[1]));
      }
    }
  }
}

export const size = (gb: number) => (gb < 1 ? `${Math.round(gb * 1024)} MB` : `${gb.toFixed(1)} GB`);
