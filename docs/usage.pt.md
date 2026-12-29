# Usar os serviços

`llm`, `embeddings`, `reranker`, `rag` e `reader` são APIs REST: HTTP com JSON e o cabeçalho `Authorization: Bearer <token>`. Qualquer linguagem com um cliente HTTP funciona; aqui, a mesma requisição em curl, Python, JavaScript (Node 18+), Go, Java (17+), C# (.NET 8) e Rust. `vectors` (PostgreSQL), `cache` (Redis) e `storage` (S3) usam seu próprio protocolo: qualquer driver de PostgreSQL, cliente de Redis ou SDK de S3 funciona.

Cada exemplo lê a ficha de conexão do deploy como variáveis de ambiente. Suas chaves (`*_API_KEY`, senhas) são geradas pelo Teselia no primeiro deploy e mantidas nos seguintes (novas só após `teselia destroy --purge`); também estão na UI e em `GET /api/deployments/{nome}/outputs`. Não são o token do Teselia (`state/api.key`, `teselia users add`): esse gerencia o Teselia, estas usam cada serviço.

=== "CLI"

    ```bash
    teselia outputs demo > connection.env
    set -a; source connection.env; set +a
    ```

Python: `pip install openai requests boto3 "psycopg[binary]" redis`. Rust: `reqwest` (features `blocking`, `json`) e `serde_json`. Só o que usar.

## API do Teselia

O mesmo que a CLI, por HTTP (`teselia serve`). Token de administrador em `state/api.key`, ou o de um usuário de `teselia users add`.

=== "curl"

    ```bash
    TOKEN=$(cat state/api.key)
    curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
      -d '{"name": "demo", "components": ["llm"]}' http://127.0.0.1:8700/api/deployments
    curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8700/api/deployments/demo
    curl -H "Authorization: Bearer $TOKEN" "http://127.0.0.1:8700/api/deployments/demo/outputs?format=env"
    ```

A primeira responde (e o deploy continua em segundo plano):

```json
{
  "name": "demo",
  "status": "deploying",
  "notes": []
}
```

Todos os endpoints, com seus campos: http://127.0.0.1:8700/docs.

## llm

Compatível com OpenAI: qualquer cliente da OpenAI funciona com `LLM_URL` e `LLM_API_KEY`.

=== "curl"

    ```bash
    curl $LLM_URL/chat/completions -H "Authorization: Bearer $LLM_API_KEY" -H "Content-Type: application/json" \
      -d "{\"model\": \"$LLM_MODEL\", \"messages\": [{\"role\": \"user\", \"content\": \"Hello\"}]}"
    ```

=== "Python"

    ```python
    import os
    from openai import OpenAI

    client = OpenAI(base_url=os.environ["LLM_URL"], api_key=os.environ["LLM_API_KEY"])
    reply = client.chat.completions.create(model=os.environ["LLM_MODEL"],
                                           messages=[{"role": "user", "content": "Hello"}])
    print(reply.choices[0].message.content)
    ```

=== "JavaScript"

    ```javascript
    const response = await fetch(`${process.env.LLM_URL}/chat/completions`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.LLM_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({"model": process.env.LLM_MODEL, "messages": [{"role": "user", "content": "Hello"}]}),
    });
    console.log(await response.json());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    	"strings"
    )

    func main() {
    	body := fmt.Sprintf(`{"model": %q, "messages": [{"role": "user", "content": "Hello"}]}`, os.Getenv("LLM_MODEL"))
    	request, _ := http.NewRequest("POST", os.Getenv("LLM_URL")+"/chat/completions", strings.NewReader(body))
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("LLM_API_KEY"))
    	request.Header.Set("Content-Type", "application/json")
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	answer, _ := io.ReadAll(response.Body)
    	fmt.Println(string(answer))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;

    public class Main {
        public static void main(String[] args) throws Exception {
            String body = """
                {"model": "%s", "messages": [{"role": "user", "content": "Hello"}]}""".formatted(System.getenv("LLM_MODEL"));
            var request = HttpRequest.newBuilder(URI.create(System.getenv("LLM_URL") + "/chat/completions"))
                .header("Authorization", "Bearer " + System.getenv("LLM_API_KEY"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;
    using System.Text;

    var model = Environment.GetEnvironmentVariable("LLM_MODEL");
    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("LLM_API_KEY"));
    var body = $$"""{"model": "{{model}}", "messages": [{"role": "user", "content": "Hello"}]}""";
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("LLM_URL") + "/chat/completions",
        new StringContent(body, Encoding.UTF8, "application/json"));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let model = var("LLM_MODEL")?;
        let answer = reqwest::blocking::Client::new()
            .post(format!("{}/chat/completions", var("LLM_URL")?))
            .bearer_auth(var("LLM_API_KEY")?)
            .json(&serde_json::json!({"model": model, "messages": [{"role": "user", "content": "Hello"}]}))
            .send()?
            .text()?;
        println!("{answer}");
        Ok(())
    }
    ```

Resposta:

```json
{
  "id": "chatcmpl-a1b2c3",
  "object": "chat.completion",
  "created": 1767016931,
  "model": "unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M",
  "choices": [
    {
      "index": 0,
      "message": {
        "role": "assistant",
        "content": "Hello! How can I help you?"
      },
      "finish_reason": "stop"
    }
  ],
  "usage": {
    "prompt_tokens": 9,
    "completion_tokens": 8,
    "total_tokens": 17
  }
}
```

## embeddings

Os modelos e5 esperam os prefixos `query: ` (perguntas) e `passage: ` (documentos).

=== "curl"

    ```bash
    curl $EMBEDDINGS_URL/embed -H "Authorization: Bearer $EMBEDDINGS_API_KEY" -H "Content-Type: application/json" \
      -d '{"inputs": ["query: what is a reservoir?"]}'
    ```

=== "Python"

    ```python
    import os
    import requests

    vectors = requests.post(f"{os.environ['EMBEDDINGS_URL']}/embed",
                            headers={"Authorization": f"Bearer {os.environ['EMBEDDINGS_API_KEY']}"},
                            json={"inputs": ["query: what is a reservoir?"]}).json()
    print(len(vectors[0]))
    ```

=== "JavaScript"

    ```javascript
    const response = await fetch(`${process.env.EMBEDDINGS_URL}/embed`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.EMBEDDINGS_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({"inputs": ["query: what is a reservoir?"]}),
    });
    console.log(await response.json());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    	"strings"
    )

    func main() {
    	body := `{"inputs": ["query: what is a reservoir?"]}`
    	request, _ := http.NewRequest("POST", os.Getenv("EMBEDDINGS_URL")+"/embed", strings.NewReader(body))
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("EMBEDDINGS_API_KEY"))
    	request.Header.Set("Content-Type", "application/json")
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	answer, _ := io.ReadAll(response.Body)
    	fmt.Println(string(answer))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;

    public class Main {
        public static void main(String[] args) throws Exception {
            String body = """
                {"inputs": ["query: what is a reservoir?"]}""";
            var request = HttpRequest.newBuilder(URI.create(System.getenv("EMBEDDINGS_URL") + "/embed"))
                .header("Authorization", "Bearer " + System.getenv("EMBEDDINGS_API_KEY"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;
    using System.Text;

    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("EMBEDDINGS_API_KEY"));
    var body = """{"inputs": ["query: what is a reservoir?"]}""";
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("EMBEDDINGS_URL") + "/embed",
        new StringContent(body, Encoding.UTF8, "application/json"));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let answer = reqwest::blocking::Client::new()
            .post(format!("{}/embed", var("EMBEDDINGS_URL")?))
            .bearer_auth(var("EMBEDDINGS_API_KEY")?)
            .json(&serde_json::json!({"inputs": ["query: what is a reservoir?"]}))
            .send()?
            .text()?;
        println!("{answer}");
        Ok(())
    }
    ```

Resposta: um vetor por texto (768 números com e5-base; aqui, encurtado):

```json
[[0.0213, -0.0457, 0.0081, 0.0332]]
```

Também compatível com OpenAI (`/v1/embeddings`):

=== "Python"

    ```python
    import os
    from openai import OpenAI

    client = OpenAI(base_url=os.environ["EMBEDDINGS_URL"] + "/v1", api_key=os.environ["EMBEDDINGS_API_KEY"])
    vector = client.embeddings.create(model=os.environ["EMBEDDINGS_MODEL"], input="query: what is a reservoir?")
    print(len(vector.data[0].embedding))
    ```

## reranker

=== "curl"

    ```bash
    curl $RERANKER_URL/rerank -H "Authorization: Bearer $RERANKER_API_KEY" -H "Content-Type: application/json" \
      -d '{"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}'
    ```

=== "Python"

    ```python
    import os
    import requests

    ranking = requests.post(f"{os.environ['RERANKER_URL']}/rerank",
                            headers={"Authorization": f"Bearer {os.environ['RERANKER_API_KEY']}"},
                            json={"query": "office hours",
                                  "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}).json()
    print(ranking)
    ```

=== "JavaScript"

    ```javascript
    const response = await fetch(`${process.env.RERANKER_URL}/rerank`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.RERANKER_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}),
    });
    console.log(await response.json());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    	"strings"
    )

    func main() {
    	body := `{"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}`
    	request, _ := http.NewRequest("POST", os.Getenv("RERANKER_URL")+"/rerank", strings.NewReader(body))
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("RERANKER_API_KEY"))
    	request.Header.Set("Content-Type", "application/json")
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	answer, _ := io.ReadAll(response.Body)
    	fmt.Println(string(answer))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;

    public class Main {
        public static void main(String[] args) throws Exception {
            String body = """
                {"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}""";
            var request = HttpRequest.newBuilder(URI.create(System.getenv("RERANKER_URL") + "/rerank"))
                .header("Authorization", "Bearer " + System.getenv("RERANKER_API_KEY"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;
    using System.Text;

    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("RERANKER_API_KEY"));
    var body = """{"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}""";
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("RERANKER_URL") + "/rerank",
        new StringContent(body, Encoding.UTF8, "application/json"));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let answer = reqwest::blocking::Client::new()
            .post(format!("{}/rerank", var("RERANKER_URL")?))
            .bearer_auth(var("RERANKER_API_KEY")?)
            .json(&serde_json::json!({"query": "office hours", "texts": ["We open from 8:00 to 16:00", "The water is treated daily"]}))
            .send()?
            .text()?;
        println!("{answer}");
        Ok(())
    }
    ```

Resposta: o mais relevante primeiro (`index` é a posição em `texts`):

```json
[
  {
    "index": 0,
    "score": 0.9987
  },
  {
    "index": 1,
    "score": 0.0003
  }
]
```

## rag

Enviar um documento (`multipart/form-data`, como um formulário web). É processado em segundo plano: quando `status` for `ready`, já dá para perguntar.

=== "curl"

    ```bash
    curl $RAG_URL/v1/collections/manuals/documents -H "Authorization: Bearer $RAG_API_KEY" \
      -F file=@manual.pdf -F title="Manual"
    curl $RAG_URL/v1/collections/manuals/documents/<id> -H "Authorization: Bearer $RAG_API_KEY"
    ```

=== "Python"

    ```python
    import os
    import requests

    rag, headers = os.environ["RAG_URL"], {"Authorization": f"Bearer {os.environ['RAG_API_KEY']}"}
    with open("manual.pdf", "rb") as f:
        document = requests.post(f"{rag}/v1/collections/manuals/documents", headers=headers,
                                 files={"file": f}, data={"title": "Manual"}).json()
    print(requests.get(f"{rag}/v1/collections/manuals/documents/{document['id']}", headers=headers).json()["status"])
    ```

Resposta (202):

```json
{
  "id": "3f2b6c1e-8a4d-4f7b-9c2e-5d1a0b7e9f42",
  "collection": "manuals",
  "title": "Manual",
  "filename": "manual.pdf",
  "size_bytes": 482133,
  "status": "pending",
  "stage": null,
  "message": null,
  "error_code": null,
  "chunk_count": null,
  "embedding_model": null,
  "details": {},
  "created_at": "2026-12-29T14:02:11.483Z",
  "updated_at": "2026-12-29T14:02:11.483Z"
}
```

### Perguntar

=== "curl"

    ```bash
    curl $RAG_URL/v1/answer -H "Authorization: Bearer $RAG_API_KEY" -H "Content-Type: application/json" \
      -d '{"question": "What are the office hours?", "collections": ["manuals"]}'
    ```

=== "Python"

    ```python
    import os
    import requests

    answer = requests.post(f"{os.environ['RAG_URL']}/v1/answer",
                           headers={"Authorization": f"Bearer {os.environ['RAG_API_KEY']}"},
                           json={"question": "What are the office hours?", "collections": ["manuals"]}).json()
    print(answer["answer"])
    ```

=== "JavaScript"

    ```javascript
    const response = await fetch(`${process.env.RAG_URL}/v1/answer`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.RAG_API_KEY}`, "Content-Type": "application/json" },
      body: JSON.stringify({"question": "What are the office hours?", "collections": ["manuals"]}),
    });
    console.log(await response.json());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    	"strings"
    )

    func main() {
    	body := `{"question": "What are the office hours?", "collections": ["manuals"]}`
    	request, _ := http.NewRequest("POST", os.Getenv("RAG_URL")+"/v1/answer", strings.NewReader(body))
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("RAG_API_KEY"))
    	request.Header.Set("Content-Type", "application/json")
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	answer, _ := io.ReadAll(response.Body)
    	fmt.Println(string(answer))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;

    public class Main {
        public static void main(String[] args) throws Exception {
            String body = """
                {"question": "What are the office hours?", "collections": ["manuals"]}""";
            var request = HttpRequest.newBuilder(URI.create(System.getenv("RAG_URL") + "/v1/answer"))
                .header("Authorization", "Bearer " + System.getenv("RAG_API_KEY"))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;
    using System.Text;

    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("RAG_API_KEY"));
    var body = """{"question": "What are the office hours?", "collections": ["manuals"]}""";
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("RAG_URL") + "/v1/answer",
        new StringContent(body, Encoding.UTF8, "application/json"));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let answer = reqwest::blocking::Client::new()
            .post(format!("{}/v1/answer", var("RAG_URL")?))
            .bearer_auth(var("RAG_API_KEY")?)
            .json(&serde_json::json!({"question": "What are the office hours?", "collections": ["manuals"]}))
            .send()?
            .text()?;
        println!("{answer}");
        Ok(())
    }
    ```

Resposta (`references`: os fragmentos citados como [n]; `metadata` encurtado):

```json
{
  "outcome": "answered",
  "answer": "The offices open from 8:00 to 16:00 [1].",
  "references": [
    {
      "n": 1,
      "document_id": "3f2b6c1e-8a4d-4f7b-9c2e-5d1a0b7e9f42",
      "collection": "manuals",
      "title": "Manual",
      "pages": [
        3
      ],
      "slides": [],
      "section": "Office hours",
      "chunk_index": 4,
      "excerpt": "We open from 8:00 to 16:00, Monday to Friday",
      "similarity": 0.8731
    }
  ],
  "grounded": true,
  "cached": false,
  "failed_component": null,
  "failure_reason": null,
  "metadata": {
    "search_query": "What are the office hours?",
    "candidates": 12,
    "contexts_used": 3
  },
  "finish_reason": "stop",
  "tokens": 412,
  "model": "unsloth/Qwen3-4B-Instruct-2507-GGUF:Q4_K_M"
}
```

## reader

O arquivo como está, no corpo. A resposta é NDJSON: um JSON por linha, com o progresso e no final `result` (ou `error`).

=== "curl"

    ```bash
    curl "$READER_URL/v1/read/file?filename=report.pdf" -H "Authorization: Bearer $READER_API_KEY" \
      --data-binary @report.pdf
    ```

=== "Python"

    ```python
    import os
    import requests

    with open("report.pdf", "rb") as f:
        lines = requests.post(f"{os.environ['READER_URL']}/v1/read/file", params={"filename": "report.pdf"},
                              headers={"Authorization": f"Bearer {os.environ['READER_API_KEY']}"}, data=f).text
    print(lines.splitlines()[-1])
    ```

=== "JavaScript"

    ```javascript
    import { readFile } from "node:fs/promises";

    const response = await fetch(`${process.env.READER_URL}/v1/read/file?filename=report.pdf`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.READER_API_KEY}` },
      body: await readFile("report.pdf"),
    });
    console.log(await response.text());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    )

    func main() {
    	file, err := os.Open("report.pdf")
    	if err != nil {
    		panic(err)
    	}
    	defer file.Close()
    	request, _ := http.NewRequest("POST", os.Getenv("READER_URL")+"/v1/read/file?filename=report.pdf", file)
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("READER_API_KEY"))
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	lines, _ := io.ReadAll(response.Body)
    	fmt.Println(string(lines))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;
    import java.nio.file.Path;

    public class Main {
        public static void main(String[] args) throws Exception {
            var request = HttpRequest.newBuilder(URI.create(System.getenv("READER_URL") + "/v1/read/file?filename=report.pdf"))
                .header("Authorization", "Bearer " + System.getenv("READER_API_KEY"))
                .POST(HttpRequest.BodyPublishers.ofFile(Path.of("report.pdf"))).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;

    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("READER_API_KEY"));
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("READER_URL") + "/v1/read/file?filename=report.pdf",
        new ByteArrayContent(File.ReadAllBytes("report.pdf")));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let lines = reqwest::blocking::Client::new()
            .post(format!("{}/v1/read/file?filename=report.pdf", var("READER_URL")?))
            .bearer_auth(var("READER_API_KEY")?)
            .body(std::fs::read("report.pdf")?)
            .send()?
            .text()?;
        println!("{lines}");
        Ok(())
    }
    ```

Resposta:

```json
{"progress": "Extrayendo el texto"}
{"result": {"sections": [{"text": "# Report\n\nSales grew 12% in 2026.", "metadata": {"page": 1}}, {"text": "| Month | Sales |\n|---|---|\n| Jan | 120 |", "metadata": {"page": 2}}], "stats": {"pages": 2, "ocr_pages": 0, "empty_pages": 0}}}
```

### Só o texto

`?format=pages`: JSON, uma entrada por página (slide ou planilha) com seu texto. `?format=text`: só o texto (texto puro, as seções separadas por uma linha em branco). Os dois respondem ao terminar a leitura (um erro: 422 com `code` e `message`); para PDFs escaneados longos, o NDJSON mantém a conexão viva. Também em `POST /v1/read`.

=== "curl"

    ```bash
    curl "$READER_URL/v1/read/file?filename=report.pdf&format=pages" -H "Authorization: Bearer $READER_API_KEY" \
      --data-binary @report.pdf
    curl "$READER_URL/v1/read/file?filename=report.pdf&format=text" -H "Authorization: Bearer $READER_API_KEY" \
      --data-binary @report.pdf
    ```

=== "Python"

    ```python
    import os
    import requests

    with open("report.pdf", "rb") as f:
        pages = requests.post(f"{os.environ['READER_URL']}/v1/read/file",
                              params={"filename": "report.pdf", "format": "pages"},
                              headers={"Authorization": f"Bearer {os.environ['READER_API_KEY']}"}, data=f).json()
    for page in pages:
        print(page)
    ```

=== "JavaScript"

    ```javascript
    import { readFile } from "node:fs/promises";

    const response = await fetch(`${process.env.READER_URL}/v1/read/file?filename=report.pdf&format=pages`, {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.READER_API_KEY}` },
      body: await readFile("report.pdf"),
    });
    console.log(await response.text());
    ```

=== "Go"

    ```go
    package main

    import (
    	"fmt"
    	"io"
    	"net/http"
    	"os"
    )

    func main() {
    	file, err := os.Open("report.pdf")
    	if err != nil {
    		panic(err)
    	}
    	defer file.Close()
    	request, _ := http.NewRequest("POST", os.Getenv("READER_URL")+"/v1/read/file?filename=report.pdf&format=pages", file)
    	request.Header.Set("Authorization", "Bearer "+os.Getenv("READER_API_KEY"))
    	response, err := http.DefaultClient.Do(request)
    	if err != nil {
    		panic(err)
    	}
    	defer response.Body.Close()
    	lines, _ := io.ReadAll(response.Body)
    	fmt.Println(string(lines))
    }
    ```

=== "Java"

    ```java
    import java.net.URI;
    import java.net.http.*;
    import java.nio.file.Path;

    public class Main {
        public static void main(String[] args) throws Exception {
            var request = HttpRequest.newBuilder(URI.create(System.getenv("READER_URL") + "/v1/read/file?filename=report.pdf&format=pages"))
                .header("Authorization", "Bearer " + System.getenv("READER_API_KEY"))
                .POST(HttpRequest.BodyPublishers.ofFile(Path.of("report.pdf"))).build();
            var response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString());
            System.out.println(response.body());
        }
    }
    ```

=== "C#"

    ```csharp
    using System.Net.Http.Headers;

    using var client = new HttpClient();
    client.DefaultRequestHeaders.Authorization =
        new AuthenticationHeaderValue("Bearer", Environment.GetEnvironmentVariable("READER_API_KEY"));
    var response = await client.PostAsync(Environment.GetEnvironmentVariable("READER_URL") + "/v1/read/file?filename=report.pdf&format=pages",
        new ByteArrayContent(File.ReadAllBytes("report.pdf")));
    Console.WriteLine(await response.Content.ReadAsStringAsync());
    ```

=== "Rust"

    ```rust
    use std::env::var;

    fn main() -> Result<(), Box<dyn std::error::Error>> {
        let lines = reqwest::blocking::Client::new()
            .post(format!("{}/v1/read/file?filename=report.pdf&format=pages", var("READER_URL")?))
            .bearer_auth(var("READER_API_KEY")?)
            .body(std::fs::read("report.pdf")?)
            .send()?
            .text()?;
        println!("{lines}");
        Ok(())
    }
    ```

Resposta com `format=pages` (`page`, `slide` ou `sheet`; Word, CSV e texto trazem só `text`):

```json
[
  {
    "page": 1,
    "text": "# Report\n\nSales grew 12% in 2026."
  },
  {
    "page": 2,
    "text": "| Month | Sales |\n|---|---|\n| Jan | 120 |"
  }
]
```

Resposta com `format=text`:

```text
# Report

Sales grew 12% in 2026.

| Month | Sales |
|---|---|
| Jan | 120 |
```

## storage

S3: qualquer SDK de S3 (AWS SDK para Java, JavaScript, Go, .NET, Rust...).

=== "Python"

    ```python
    import os
    import boto3

    s3 = boto3.client("s3", endpoint_url=os.environ["S3_ENDPOINT"], region_name=os.environ["S3_REGION"],
                      aws_access_key_id=os.environ["S3_ACCESS_KEY"], aws_secret_access_key=os.environ["S3_SECRET_KEY"])
    s3.create_bucket(Bucket="docs")
    s3.upload_file("report.pdf", "docs", "report.pdf")
    print([o["Key"] for o in s3.list_objects_v2(Bucket="docs").get("Contents", [])])
    ```

## vectors

PostgreSQL com pgvector: qualquer driver de PostgreSQL (JDBC, `pg` no Node, `pgx` no Go, Npgsql...).

=== "Python"

    ```python
    import os
    import psycopg

    with psycopg.connect(os.environ["VECTORS_URL"]) as db:
        db.execute("CREATE TABLE IF NOT EXISTS items (id serial PRIMARY KEY, embedding vector(3))")
        db.execute("INSERT INTO items (embedding) VALUES ('[1,2,3]'), ('[3,2,1]')")
        print(db.execute("SELECT id FROM items ORDER BY embedding <=> '[1,2,2]' LIMIT 1").fetchone())
    ```

## cache

Redis (Valkey): qualquer cliente de Redis (Jedis, `ioredis`, `go-redis`, StackExchange.Redis...).

=== "CLI"

    ```bash
    redis-cli -u "$CACHE_URL" ping
    ```

=== "Python"

    ```python
    import os
    import redis

    cache = redis.from_url(os.environ["CACHE_URL"])
    cache.set("greeting", "hello", ex=60)
    print(cache.get("greeting"))
    ```
