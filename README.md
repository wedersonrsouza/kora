<h1 align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="marca/palavra-cor.svg">
    <img src="marca/palavra-tinta.svg" height="64" alt="Kora">
  </picture>
</h1>

<p align="center"><em>Kora</em> = "salvar" em Akan.</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776ab">
  <img alt="Licença MIT" src="https://img.shields.io/badge/licen%C3%A7a-MIT-green">
</p>

Kora é um bot do Telegram que transforma links soltos em notas organizadas no seu vault do Obsidian.
Você manda o link de um Reel, TikTok, tweet, post do Reddit ou do LinkedIn, vídeo ou artigo; a Kora baixa o que for preciso, transcreve o
áudio, pede a uma IA um resumo e uma categoria e grava uma nota pronta para consultar (e para os seus
assistentes de IA consultarem).

- [Como funciona](#como-funciona)
- [O que ela salva](#o-que-ela-salva)
- [A nota que ela cria](#a-nota-que-ela-cria)
- [Ferramentas disponíveis](#ferramentas-disponíveis)
- [Instalação e configuração](#instalação-e-configuração)
- [Provedores de IA](#provedores-de-ia)
- [Interface web](#interface-web)
- [Rodando no dia a dia](#rodando-no-dia-a-dia)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Desenvolvimento](#desenvolvimento)
- [Limitações conhecidas](#limitações-conhecidas)
- [Próximos passos](#próximos-passos)
- [Identidade visual](#identidade-visual)
- [Contribuindo](#contribuindo)
- [Licença](#licença)

## Como funciona

![Fluxo da Kora: Telegram, bot, fila, worker em lotes e vault do Obsidian](docs/img/fluxo.svg)

1. **Entrada.** O bot recebe a mensagem (só do seu `chat_id`; qualquer outro chat é ignorado), extrai as URLs,
   resolve links encurtados (`vt.tiktok.com`, `t.co`, `redd.it`, `reddit.com/r/…/s/…`…), remove parâmetros de rastreio e grava na fila. Links
   repetidos são reconhecidos pela URL canônica e não são salvos de novo.
2. **Lote.** O worker não fica rodando o tempo todo: um timer o dispara 1 hora depois de ligar o computador e,
   depois, 8 horas após o fim de cada lote. Cada lote esvazia a fila e termina. Você pode pedir um lote na hora
   com `/processar`.
3. **Para cada link, o worker:**
   1. **Extrai os metadados** (título, autor, legenda, data) com `yt-dlp`, com alternativas para o que ele não
      cobre (texto completo de tweets, posts de foto do Instagram, páginas web).
   2. **Obtém o conteúdo:** legenda do vídeo feita pelo próprio site, quando existe; senão baixa só o áudio e
      transcreve com `faster-whisper` (local, na CPU), e apaga o áudio em seguida. Para artigos, extrai o texto
      com `trafilatura`.
   3. **Pede à IA** título, resumo, pontos-chave, categoria e tags, com a taxonomia fixa e as tags que você já
      usa no vault (para reaproveitar em vez de criar sinônimos).
   4. **Grava a nota** em `Referencias/Salvos/<categoria>/` e responde no Telegram:
      `salvo em design: <título>` + a primeira frase do resumo.
4. **Se algo falha**, o item é tentado de novo (3 tentativas, com espera de 1 e 2 minutos dentro do lote). Depois
   disso fica como `falhou` e o bot avisa. Se só a IA falhar, a nota é salva mesmo assim, em `_inbox/` com
   `status: pendente`, e pode ser reprocessada depois (`kora-reclassify`).

O vault é a fonte da verdade: nada importante fica só no banco. A fila SQLite guarda apenas o andamento.

## O que ela salva

| Origem | Metadados | Conteúdo | Observações |
|---|---|---|---|
| **Instagram Reels** | autor, legenda, data | transcrição do áudio | funciona sem login |
| **Instagram post de foto e carrossel** | autor, legenda | texto lido das imagens (OCR) | sem login só o primeiro slide; para o carrossel inteiro aponte `IMAGENS_COOKIES` |
| **TikTok (carrossel `/photo/`)** | autor, legenda | texto lido das imagens (OCR) | imagens baixadas com `gallery-dl` |
| **TikTok (vídeo)** | autor, legenda | transcrição do áudio | exige o `curl_cffi` (já incluído): o TikTok bloqueia clientes sem impersonação |
| **X / Twitter** | autor, data, **texto completo** | transcrição do vídeo ou texto lido das fotos (OCR) | o `yt-dlp` corta tweets longos; o texto inteiro vem da API pública FixTweet |
| **Reddit** | título, autor, subreddit, data, texto do post | texto da página citada, transcrição do vídeo, texto das imagens (OCR) ou, na falta, os 5 comentários principais | lido pelo JSON público (`/comments/<id>.json`); link de comentário vira o post. **O Reddit costuma bloquear essa leitura (403)** e não libera mais apps novos da Data API fora de moderação; aí cai para o `yt-dlp` (vídeos, que também passou a pedir login) e para o **oEmbed oficial**, que dá título, autor e subreddit, sem o texto. O bot então sugere mandar um **print do post** com o link na legenda, que vira nota completa pelo OCR |
| **LinkedIn** | autor, data, **texto completo do post** | texto da página citada, se o post for curto | lido do JSON-LD da página pública, sem login. Links `lnkd.in` do post viram o endereço real. `/posts/…` e `/feed/update/urn:li:activity:…` são o mesmo post. Se o LinkedIn mostrar a tela de login, o bot sugere mandar um print. As imagens do post ainda não são lidas |
| **Artigos e páginas** | título, autor, data | texto do artigo | extraído com `trafilatura`; sem texto suficiente, cai para o título e a descrição |
| **YouTube** | título, canal, descrição | legenda do site ou transcrição | o YouTube pode pedir login (anti-bot) e a Kora ainda não usa cookies; veja [limitações](#limitações-conhecidas) |
| **Prints e fotos enviados direto** | legenda da mensagem | texto lido da imagem (OCR) | a imagem sempre fica na nota; com `IMAGENS_VISAO` o modelo também descreve o que ela mostra. Links na legenda viram notas próprias |

**Imagens como referência.** Por padrão a Kora lê o texto das imagens e descarta os arquivos. Para guardar as
imagens na nota (`## Imagens`, em `Referencias/Salvos/_anexos/<id>/`, versionadas junto com o vault), escreva
uma palavra com o link: `ref`, `imagem`, `imagens`, `foto` ou `#ref`. Isso vale também para um link já salvo:
reenvie com a palavra e a nota é refeita com as imagens. Quando o OCR acha pouco texto (menos de 80 caracteres),
a Kora guarda as imagens sozinha, porque aí a imagem é o conteúdo.

Vídeos com mais de `MAX_AUDIO_MINUTES` (30 por padrão) ficam só com a legenda, sem transcrição. Vídeo sem
fala gera nota sem a seção de transcrição, e isso é esperado.

## A nota que ela cria

```markdown
---
criado: 2026-10-17
tipo: link
plataforma: instagram
url: "https://www.instagram.com/reel/EXEMPLO/"
autor: "Fulano de Tal"
publicado: 2026-10-16
capa: "[[Referencias/Salvos/_anexos/capas/k1a2b3c4d.webp]]"
categoria: IA
tags: [claude, plugins, produtividade]
status: processado
ia: "ollama/gemma4"
---

# Título gerado pela IA

## Resumo
Texto de 3 a 5 linhas.

## Pontos-chave
- Primeiro ponto.
- Segundo ponto.

## Legenda original
Legenda do post, como foi publicada.

## Transcrição
> [!note]- Transcrição completa
> Linha a linha, em um bloco recolhido no Obsidian.
```

`status` é `processado` quando a IA classificou e `pendente` quando não. Artigos trazem `## Conteúdo` no lugar da
transcrição. Reprocessar o mesmo link sobrescreve a mesma nota, não cria cópia.

### Categorias

| Categoria | O que entra |
|---|---|
| `programação` | código, arquitetura, DevOps, repositórios e ferramentas de desenvolvimento |
| `IA` | modelos, agentes, técnicas e novidades de inteligência artificial em si |
| `design` | UI/UX, motion, inspiração visual, identidade visual |
| `negócios` | marketing, vendas, produto, freelas, carreira |
| `finanças` | investimentos, economia pessoal, impostos |
| `saúde` | exercício, alimentação, sono, saúde mental |
| `casa` | plantas, decoração, organização, manutenção |
| `receitas` | culinária |
| `humor` | memes e vídeos engraçados |
| `outros` | quando nada se encaixa |

**Regra de desempate:** a categoria é o assunto principal do que o conteúdo *ensina*; a ferramenta usada vira
tag. "Claude faz motion graphics" vai para `design` com a tag `ia`; "os 10 repositórios do GitHub para agentes"
vai para `IA` com a tag `github`. A lista de fábrica fica em `src/kora/taxonomia.py`; ao editar as categorias na
[interface web](#interface-web), ela passa a vir de `data/categorias.json`.

## Ferramentas disponíveis

### Comandos e gestos no Telegram

| O que fazer | Para que serve |
|---|---|
| Enviar um print ou foto (com ou sem legenda) | Entra na fila como nota própria; mandar a mesma imagem de novo é reconhecido como repetido |
| Enviar um ou mais links | Entram na fila. O bot responde `na fila: …`, ou `já salvo: …` se já existir |
| `/buscar <termos>` | Lista até 5 notas que contêm **todos** os termos. Ignora maiúsculas e acentos; título e tags pesam mais que o corpo. Ex.: `/buscar motion claude` |
| `/status` | Última e próxima execução, fila, notas pendentes de IA, provedor de IA, versão do `yt-dlp`, último salvo e falhas recentes |
| `/processar` | Dispara um lote agora, sem esperar o timer |
| Responder ao aviso do bot com `categoria: design` | Move a nota para a pasta da categoria e atualiza o frontmatter. Aceita as 10 categorias, sem diferenciar maiúsculas. Para links antigos, responda à sua própria mensagem com o link |

### Linha de comando

| Comando | O que faz |
|---|---|
| `uv run kora-bot` | Inicia o bot (long polling) |
| `uv run kora-worker --once` | Roda **um lote**: esvazia a fila e sai (é o que o timer executa) |
| `uv run kora-worker` | Worker contínuo, em loop (útil em desenvolvimento) |
| `uv run kora-web [--porta N]` | Interface web local em `http://127.0.0.1:8765`: galeria, fila e ajustes |
| `uv run kora-capas [--todas]` | Dá capa às notas que ainda não têm e tenta de novo a imagem das que ficaram com a capa gerada (o site pode ter só falhado). Lê só os metadados do link, um por segundo: sem transcrição e sem IA. `--todas` refaz também as que já têm imagem |
| `uv run kora-reclassify [--limit N]` | Reprocessa notas com `status: pendente` (a IA estava fora do ar ou desligada). Mantém a data de criação e respeita categoria definida à mão. Para depois de 3 falhas seguidas do provedor |

### Serviços e scripts (`deploy/`)

| Arquivo | Função |
|---|---|
| `install.sh` / `install.sh uninstall` | Instala (ou remove) os serviços no `systemd --user`. Migra o worker contínuo antigo |
| `kora-bot.service` | Bot sempre ligado, com reinício automático em falha |
| `kora-web.service` | Interface web local, sempre ligada |
| `kora-worker.service` + `kora-worker.timer` | Lote do worker: 1 h após o boot, depois 8 h após o fim de cada lote |
| `kora-ytdlp-update.timer` | Atualiza o `yt-dlp` todo dia (os sites mudam e quebram versões antigas) |
| `update-ytdlp.sh` | O que o timer acima executa. Com `KORA_YTDLP_NIGHTLY=1` segue as versões nightly |

### No Obsidian

- **Índice `Referencias/Salvos/Salvos.md`:** criado uma única vez pelo worker, com consultas Dataview:
  recentes, por categoria, por plataforma, por tag, por mês e pendentes de IA. Pode ser editado à vontade; a
  Kora nunca o sobrescreve.
- **Capas:** cada nota tem `capa:` no frontmatter, apontando para `_anexos/capas/<id>.webp` (a imagem principal
  do link, reduzida a 640 px) ou `<id>.svg` (capa gerada: cor e sigilo da categoria e o domínio, quando o link
  não tem imagem). Numa Base do Obsidian, a visão de cartões mostra a capa escolhendo `capa` como imagem.
- **Instrução para assistentes:** você pode ensinar seu assistente de IA a procurar em `Referencias/Salvos/` pelo
  frontmatter e pelo texto, e a citar o `url` da nota.

## Instalação e configuração

**Requisitos:** Linux com `systemd` (para rodar como serviço), [uv](https://docs.astral.sh/uv/), Python 3.12+ e um
vault do Obsidian. Para a IA local, o [Ollama](https://ollama.com/). O plugin Dataview do Obsidian é necessário
só para o índice `Salvos.md`.

1. **Crie o bot** no [@BotFather](https://t.me/BotFather) e guarde o token.
2. **Descubra o seu `chat_id`:** mande uma mensagem ao bot e abra
   `https://api.telegram.org/bot<TOKEN>/getUpdates`; o número está em `"chat":{"id":…}`. (Não cole o token em
   lugar nenhum além do `.env`.)
   Para usar um **grupo** em vez da conversa direta, adicione o bot ao grupo, desligue o *privacy mode*
   (BotFather → `/setprivacy` → Disable) para ele ver as mensagens comuns e use o id do grupo (negativo) como
   `TELEGRAM_ALLOWED_CHAT_ID`.
3. **Instale e configure:**

   ```bash
   git clone https://github.com/Joaovitor12j/kora.git && cd kora
   uv sync
   cp .env.example .env     # preencha TELEGRAM_BOT_TOKEN, TELEGRAM_ALLOWED_CHAT_ID e VAULT_PATH
   ```

4. **Escolha a IA** (opcional, mas é ela que dá resumo e categoria): defina `LLM_PROVIDER` no `.env`; veja
   [Provedores de IA](#provedores-de-ia).
5. **Rode** à mão para testar ou como serviço; veja [Rodando no dia a dia](#rodando-no-dia-a-dia).

### Variáveis do `.env`

| Variável | Padrão | Descrição |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | Token do bot (@BotFather). Obrigatório |
| `TELEGRAM_ALLOWED_CHAT_ID` | — | Único chat aceito. Obrigatório |
| `VAULT_PATH` | — | Caminho absoluto do vault. Obrigatório |
| `VAULT_SAVED_DIR` | `Referencias/Salvos` | Pasta das notas, dentro do vault |
| `DB_PATH` | `data/queue.sqlite` | Banco da fila (e arquivos de estado ao lado dele) |
| `LOG_LEVEL` | `INFO` | Nível de log |
| `LLM_PROVIDER` | vazio | `anthropic`, `deepseek` ou `ollama`. Vazio desliga a IA |
| `LLM_TIMEOUT` | `60` | Segundos de espera por resposta da API |
| `LLM_MAX_CHARS` | `12000` | Limite de conteúdo enviado ao modelo (a legenda recebe um quarto disso) |
| `ANTHROPIC_API_KEY` / `ANTHROPIC_MODEL` | — / `claude-haiku-5-5` | Chave e modelo da Anthropic |
| `DEEPSEEK_API_KEY` / `DEEPSEEK_MODEL` | — / `deepseek-flash` | Chave e modelo da DeepSeek |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://localhost:11434` / `gemma4` | Servidor e modelo local |
| `WHISPER_MODEL` | `small` | Modelo do `faster-whisper` (CPU, `int8`) |
| `WHISPER_LANGUAGE` | vazio | Vazio detecta o idioma; ou `pt`, `en`… |
| `MAX_AUDIO_MINUTES` | `30` | Acima disso, só a legenda |
| `OPENAI_RACIOCINIO` | vazio | `reasoning_effort` do provedor `openai`: `none` desliga o raciocínio (nota várias vezes mais rápida), `low`, `medium`, `high`. Vazio usa o padrão do servidor e não manda o campo |
| `IMAGENS_LER` | `true` | Lê o texto das imagens de posts de foto e carrosséis (OCR local, imagens descartadas depois) |
| `IMAGENS_MAX` | `10` | Máximo de imagens lidas por post |
| `IMAGENS_COOKIES` | vazio | Caminho de um `cookies.txt` do Instagram (carrossel completo exige login) |
| `IMAGENS_VISAO` | `false` | Se o OCR achar pouco texto, manda até 4 imagens ao modelo (Anthropic ou Ollama com modelo de visão) |

O `.env` está no `.gitignore`, assim como `data/` e arquivos `cookies*.txt`. Segredos nunca vão para o vault nem
para o repositório.

## Provedores de IA

`LLM_PROVIDER` escolhe **um** provedor por vez; cada um funciona sozinho. A resposta é sempre um JSON com
`titulo`, `resumo`, `pontos_chave`, `categoria` e `tags`, validado antes de virar nota: categoria fora da lista
vira `outros`, tags são normalizadas e resumo vazio é rejeitado.

| Provedor | Como é chamado | Modelo padrão | Observações |
|---|---|---|---|
| `anthropic` | SDK oficial, com *structured outputs* (JSON Schema) | `claude-haiku-5-5` | Pago, por token. Tende a acertar mais a categoria |
| `deepseek` | API compatível com OpenAI, modo JSON | `deepseek-flash` | Pago, mais barato. O modo JSON às vezes devolve vazio; a nota fica pendente |
| `ollama` | `/api/chat` com schema | `gemma4` | Grátis e local; mais lento e menos preciso na categoria |
| `openai` | Qualquer API no padrão OpenAI (`/chat/completions`) | definido em `OPENAI_MODEL` | OpenAI, OpenRouter, Groq, LM Studio, vLLM, llama.cpp server… Tenta `json_schema`, cai para `json_object` e por fim para o schema no prompt, e lembra o que o servidor aceitou. Chave opcional; `OPENAI_VISAO=true` manda as imagens. No OpenCode Go use `https://opencode.ai/inference/go/v1` (a Kora manda o `x-opencode-session` que ele exige) e um modelo que aceite `chat-completions`. Em modelos que raciocinam, `OPENAI_RACIOCINIO=none` deixa cada nota de 4 a 5 vezes mais rápida |

Na aba Ajustes, o provedor `openai` tem **pré-configurações**: *OpenAI* (`gpt-5.4`, raciocínio baixo, com
imagens) e *OpenCode Go* (`glm-5.3-flash`, raciocínio desligado). Um clique preenche endereço, modelo,
raciocínio e visão; a chave é sua e precisa ser trocada se você mudar de serviço. Nos modelos GPT-5 da OpenAI,
que recusam `max_tokens` e temperatura fora do padrão, a Kora ajusta o pedido sozinha.

Exemplo com o OpenRouter:

```bash
LLM_PROVIDER=openai
OPENAI_BASE_URL=https://openrouter.ai/api/v1
OPENAI_MODEL=<modelo do catálogo deles>
OPENAI_API_KEY=sk-or-...
```

Se a chave faltar ou o nome estiver errado, o worker nem inicia (o erro aparece na partida, não na primeira nota).
Se a chamada falhar, a nota sai em `_inbox/` como `pendente`. Hoje **não há fallback automático** entre
provedores; veja o item 1 de [Próximos passos](#próximos-passos).

## Interface web

```bash
uv run kora-web        # ou, com o deploy/install.sh, já fica ligada: http://127.0.0.1:8765
```

<p align="center"><img src="docs/img/ui-salvos.png" width="860" alt="Aba Salvos: busca, categorias com sigilos, filtros e links agrupados por dia"></p>
<p align="center"><sub>Aba Salvos, com dados fictícios.</sub></p>

Três abas. O vault continua sendo a fonte da verdade: a galeria só lê as notas e, quando você corrige uma
categoria, move o arquivo como o bot já faz.

- **Salvos:** busca ao digitar (`/` foca o campo; mesma busca do `/buscar`, sem acento), filtros por categoria,
  plataforma, período e tag, e os links agrupados por dia. Clicar abre um painel com resumo, pontos-chave,
  legenda, transcrição, o link original e a troca de categoria. Notas sem classificação ficam em "Sem categoria".
  Cada categoria tem um sigilo próprio, desenhado em traço fino.
- **Fila:** o que está em andamento, esperando o lote, falhou (com o erro) e aguarda IA, mais o botão
  "Processar agora", que dispara um lote como o `/processar` do bot.
- **Ajustes:** provedor de IA e modelo (com teste de conexão e, no Ollama, os modelos instalados), chaves de API,
  intervalo dos lotes, modelo de transcrição, limites e categorias. Salvar reescreve o `.env` (preservando
  comentários e a permissão do arquivo), grava `data/categorias.json`, grava o intervalo em
  `~/.config/systemd/user/kora-worker.timer.d/intervalo.conf` e reinicia o bot. O worker roda em lote e lê tudo
  no próximo.

<p align="center"><img src="docs/img/ui-ajustes.png" width="860" alt="Aba Ajustes: provedor de IA, lotes e limites"></p>

**Segurança.** Só escuta em `127.0.0.1`. Toda requisição confere o `Host` (contra DNS rebinding) e toda escrita
exige JSON e `Origin` local, então uma página aberta no navegador não consegue acionar o painel. As chaves de API
são só gravadas: a tela nunca as mostra (um campo em branco mantém a chave salva). Categorias renomeadas ou
removidas não movem notas já salvas, e o nome vira pasta no vault (por isso `/ \ : * ? " < > |` são recusados).

### Acesso de fora (Tailscale)

Para abrir a Kora no celular ou em outro computador, sem expor nada na internet: o servidor continua escutando só
em `127.0.0.1` e o [Tailscale](https://tailscale.com) (rede privada entre os seus dispositivos) publica a porta com
HTTPS. O computador da Kora precisa estar ligado.

1. Instale o Tailscale no computador da Kora e no celular, com a mesma conta, e rode no computador:

   ```bash
   sudo tailscale up
   tailscale serve --bg --https=10000 8765
   ```

   O comando mostra o endereço, algo como `https://meu-pc.rede.ts.net:10000`. O `--https=10000` evita a porta 443
   (padrão do Tailscale Serve), que costuma já estar em uso; troque por outra porta livre se precisar (o Tailscale
   aceita só 443, 8443 e 10000). O `WEB_HOSTS` leva só o nome do host, sem a porta.
2. Diga à Kora quem pode entrar, em Ajustes, na seção "Acesso de fora" (ou no `.env`):

   ```
   WEB_HOSTS=meu-pc.rede.ts.net
   WEB_ALLOWED_USERS=voce@exemplo.com
   ```

   Vale na hora, sem reiniciar. Quem muda essa lista só pode ser quem abre a Kora no próprio computador.
3. Abra o endereço no celular, com o Tailscale ligado.

**Como protege.** O `tailscale serve` põe o login de quem está na sua rede no cabeçalho `Tailscale-User-Login`, e a
Kora só deixa entrar quem está em `WEB_ALLOWED_USERS` e usa um host de `WEB_HOSTS`. Como qualquer um na rede
poderia escrever esse cabeçalho, ele só vale vindo da própria máquina (de onde o `tailscale serve` repassa) ou com
a rede local liberada. Nunca use `tailscale funnel`, que torna a porta pública sem login; para a internet, use o
[Cloudflare Tunnel com o Access](#acesso-de-fora-cloudflare-tunnel). Sem `WEB_ALLOWED_USERS`, todo acesso de fora é recusado. Quem
entra de fora vê um aviso no topo e não consegue mudar a lista de quem pode entrar.

### Acesso pela rede local

Com `WEB_REDE_LOCAL=true` (no `.env` ou em Ajustes), qualquer aparelho da sua rede abre a Kora sem login, pelo IP
do servidor (`http://192.168.0.10:8765`) ou por um nome que você puser em `WEB_HOSTS` (como `kora.lan`). Quem
entra pela rede local pode tudo, como no próprio computador. Só vale para IPs privados (192.168.x.x, 10.x.x.x,
172.16–31.x.x). Nomes fora da lista são recusados, porque é assim que um site malicioso tentaria alcançar a Kora
pelo seu navegador (DNS rebinding). Fora do Docker, o servidor escuta só em `127.0.0.1`; use
`kora-web --host 0.0.0.0` para abrir à rede.

### Acesso de fora (Cloudflare Tunnel)

Para abrir a Kora pela internet com um domínio seu, sem abrir porta no roteador. O login fica com o
[Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/applications/), e a Kora confere a
assinatura do token que ele envia: sem o Access, o tunnel deixaria seus links abertos para qualquer um.

1. **Tunnel:** no painel Zero Trust, em Networks > Tunnels, crie (ou use) um tunnel e adicione um *public
   hostname*, como `kora.seudominio.com`, apontando para `http://IP-DO-SERVIDOR:8765`.
2. **Access:** em Access > Applications, crie uma aplicação *Self-hosted* para o mesmo hostname, com uma
   política que libera o seu e-mail. Na aplicação, copie a *Application Audience (AUD) Tag*.
3. **Kora**, em Ajustes (seção "Acesso de fora") ou no `.env`:

   ```
   WEB_HOSTS=kora.seudominio.com
   WEB_ALLOWED_USERS=voce@exemplo.com
   CF_ACCESS_EQUIPE=minha          # de minha.cloudflareaccess.com (Settings > Custom Pages, no Zero Trust)
   CF_ACCESS_AUD=<a AUD copiada>
   ```

**Como protege.** Tudo o que passa pelo Cloudflare chega com os cabeçalhos dele (`Cf-Ray`, `Cf-Connecting-IP`).
Nesses casos a Kora exige o token do Access (`Cf-Access-Jwt-Assertion`), confere a assinatura com as chaves
públicas da sua equipe, a AUD, o emissor e a validade, e só deixa entrar e-mails de `WEB_ALLOWED_USERS`. Mesmo
que o cloudflared rode na sua rede, o que vem por ele nunca conta como rede local. Quem entra pelo tunnel vê o
aviso no topo e não muda quem pode entrar.

## Rodando no dia a dia

**À mão** (dois terminais):

```bash
uv run kora-bot
uv run kora-worker          # contínuo; ou: uv run kora-worker --once
```

**No Windows**, dê dois cliques em `kora.bat` (ou rode no terminal). Ele sobe o bot, o worker contínuo e a
interface web, cada um na sua janela, e abre `http://127.0.0.1:8765`. Não sobe nada se algum deles já estiver
rodando, porque dois bots com o mesmo token disputam as mensagens.

```powershell
.\kora.bat           # inicia os três
.\kora.bat status    # mostra quais estão rodando
.\kora.bat parar     # encerra os três
```

Fechar uma janela encerra o serviço dela; um item que o worker estava processando volta para a fila na próxima
partida.

**Como serviço no Linux** (recomendado). Pare o bot e o worker que estiverem em terminais, porque dois bots com o mesmo
token disputam as mensagens, e rode:

```bash
deploy/install.sh
```

O bot passa a ficar sempre ligado e o worker roda em lotes (1 h após ligar o computador e 8 h depois do fim de
cada lote; só conta o tempo com a máquina ligada).

![Linha do tempo: bot sempre ligado, fila acumulando links e lotes 1 h após ligar e a cada 8 h](docs/img/lotes.svg)
O aviso "salvo em …" de cada link chega quando o lote o
processa, então pode demorar até 8 h; use `/processar` para não esperar.

```bash
systemctl --user list-timers 'kora-*'      # próximas execuções
journalctl --user -u kora-worker -f        # logs dos lotes
journalctl --user -u kora-bot -f           # logs do bot
loginctl enable-linger "$USER"             # opcional: sobe no boot, sem login
deploy/install.sh uninstall                # remove tudo
```

Para mudar o ritmo, use a aba Ajustes da [interface web](#interface-web) ou edite `OnActiveSec` e
`OnUnitInactiveSec` com `systemctl --user edit kora-worker.timer`.

Os logs de HTTP ficam silenciados de propósito: a URL da API do Telegram carrega o token do bot.

### Docker (Proxmox, servidor)

O `compose.yaml` sobe o bot, o worker contínuo e a interface web, cada um num container da mesma imagem. Serve
para deixar a Kora ligada num servidor, como um container LXC ou uma VM do Proxmox.

**Antes de subir:** pare a Kora em qualquer outra máquina (`kora.bat parar`, por exemplo). Dois bots com o mesmo
token disputam as mensagens.

```bash
git clone <seu fork> kora && cd kora
mkdir -p config data vault
cp .env.example config/.env       # preencha token, chat e IA; VAULT_PATH e DB_PATH são ignorados aqui
echo WEB_REDE_LOCAL=true >> config/.env   # interface aberta para a sua rede local
docker compose up -d --build
docker compose logs -f worker     # ou bot, web
```

- **Pastas:** `config/` guarda o `.env` (a aba Ajustes grava nele) e o `cookies.txt` do Instagram, se usar
  (`IMAGENS_COOKIES=/app/config/cookies.txt`). `data/` guarda a fila. O vault fica em `vault/`, ou onde
  `KORA_VAULT` apontar. Para levar a fila de outra máquina, copie `data/queue.sqlite` e `data/categorias.json`
  com a Kora parada nas duas.
- **Variáveis do compose:** num `.env` ao lado do `compose.yaml` (não confunda com o `config/.env`).
  `KORA_VAULT` (caminho do vault no servidor), `KORA_UID` e `KORA_GID` (dono dos arquivos do vault, padrão
  1000), `TZ` (padrão `America/Sao_Paulo`) e `KORA_WEB_PORTA` (padrão 8765).
- **Permissões:** os containers rodam como `KORA_UID:KORA_GID` (padrão 1000:1000), que precisa poder escrever em
  `config/`, `data/` e no vault. Se você criou as pastas como `root` (comum no Proxmox), rode
  `chown -R 1000:1000 config data vault` ou ponha em `KORA_UID`/`KORA_GID` o dono do vault
  (`stat -c '%u:%g' vault`).
- **Vault:** o Obsidian precisa enxergar as notas que o servidor grava. Sincronize a pasta do vault com
  Syncthing, Obsidian Sync ou um compartilhamento de rede.
- **Ajustes:** salvar a aba faz o bot e o worker recarregarem sozinhos em alguns segundos: eles saem quando o
  `.env` muda e o Docker os sobe de novo. Não há timer: o worker processa cada link assim que ele chega. Por isso
  o intervalo dos lotes e o "Processar agora" não se aplicam.
- **Interface web:** com `WEB_REDE_LOCAL=true`, abre de qualquer aparelho da rede em `http://IP-DO-SERVIDOR:8765`.
  Para a internet, use o [Cloudflare Tunnel com o Access](#acesso-de-fora-cloudflare-tunnel) ou o
  [Tailscale](#acesso-de-fora-tailscale). `KORA_WEB_ENDERECO=127.0.0.1` deixa a porta só no servidor.
- **yt-dlp:** o worker atualiza o `yt-dlp` a cada partida (`docker compose restart worker` força uma). Para
  atualizar a Kora: `git pull && docker compose up -d --build`.
- **Ollama em outra máquina:** `OLLAMA_BASE_URL` precisa do IP dela, porque `localhost` é o próprio container.
- **Proxmox LXC:** o Docker dentro de um container LXC pede `nesting` ligado (Opções > Recursos do container;
  num LXC sem privilégios, também `keyctl`). Numa VM não precisa de nada.

## Estrutura do repositório

```
src/kora/
├── bot.py             # Telegram: links, /buscar, /status, /processar, correção de categoria
├── worker.py          # lote (--once) e modo contínuo; orquestra extração, IA e nota
├── urls.py            # extrai, resolve e canonicaliza URLs
├── db.py              # fila SQLite: status, tentativas, backoff
├── extractors/        # yt-dlp, legendas, artigos (trafilatura), alternativas (FixTweet, og:tags, oEmbed)
├── media.py           # legenda do site ou áudio -> transcrição
├── transcribe.py      # faster-whisper
├── llm/               # provedores (anthropic, deepseek, ollama), prompt, schema
├── classificar.py     # aplica a resposta da IA ao Meta
├── taxonomia.py       # categorias e regra de desempate
├── vault.py           # escreve, lê e move notas; tags existentes
├── busca.py           # /buscar
├── correcao.py        # "categoria: X" por resposta
├── reclassificar.py   # kora-reclassify
├── indice.py          # cria o Salvos.md
├── agenda.py          # registro das execuções e consulta ao timer do systemd
├── status.py          # texto do /status
├── web/               # interface web: app.py (rotas), acervo.py (galeria), ajustes.py, templates/, static/
└── config.py, logs.py, telegram_api.py
deploy/                # units do systemd e scripts de instalação
marca/                 # identidade visual: logos, ícones e guia (marca/README.md)
tests/                 # testes automatizados
```

## Desenvolvimento

```bash
uv sync
uv run pytest          # a suíte inteira roda em poucos segundos, sem rede
```

Os testes não chamam a rede nem o systemd real: provedores de IA, Telegram e `systemctl` são simulados.

## Limitações conhecidas

- **Retenção do Telegram:** o Telegram guarda mensagens não lidas por 24 h. Se o bot ficar parado por mais
  tempo, os links enviados nesse intervalo se perdem. A fila local não tem esse limite, porque o bot a alimenta
  na hora.
- **Atraso dos lotes:** a nota e o aviso chegam quando o lote roda (até 8 h). `/processar` resolve na hora.
- **Carrosséis:** o OCR só lê texto; imagem sem texto exige `IMAGENS_VISAO`. O Instagram só entrega o carrossel completo com cookies de login.
- **YouTube:** pode exigir login por causa do anti-bot, e a Kora ainda não usa cookies.
- **Instagram e TikTok mudam:** o `yt-dlp` quebra de tempos em tempos; por isso a atualização diária.
- **Modelos locais pequenos** podem errar a categoria. Corrija respondendo `categoria: X`.
- **Um provedor de IA por vez, sem fallback.**
- **Busca simples:** varre os arquivos do vault (todos os termos, sem acento). Basta até algumas centenas de
  notas; depois disso, embeddings.

## Próximos passos

Orquestrador de IA com fallback entre provedores, bot no WhatsApp, tradução para o idioma escolhido, notas de
receita estruturadas e busca por embeddings. Detalhes em [docs/ROADMAP.md](docs/ROADMAP.md).

## Identidade visual

<p align="center"><img src="marca/simbolo-cor.svg" height="120" alt="Símbolo da Kora: o k formado por uma haste de marcador de página ciano e um chevron magenta"></p>

O **k** é um marcador de página: a haste (ciano, com o entalhe em V) é o marcador, e o braço e a perna formam um
chevron magenta, o mesmo traço dos padrões geométricos de inspiração Akan do avatar. Salvar, o nome e a origem num
desenho só. A interface segue a marca: fundo Noite, cor só em destaque (ciano = ativo, magenta = pendente ou
alerta), sem brilho em botões e cartões, títulos em Bricolage Grotesque e texto em Instrument Sans, e um sigilo
próprio por categoria, desenhado com o vocabulário do k.

| Noite | Ciano | Magenta | Névoa | Tinta |
|---|---|---|---|---|
| `#070A1C` | `#3DF0FF` | `#F046B4` | `#E7ECFF` | `#15130F` |

Logos, ícones, PNGs e o guia de uso (área de proteção, o que não fazer, como regerar) estão em [`marca/`](marca/README.md).

## Contribuindo

Issues e PRs são bem-vindos. Antes de abrir um PR, rode `uv run pytest`. Nunca inclua tokens, chaves, cookies ou
arquivos de configuração e dados locais em issues, logs ou commits.

## Licença

[MIT](LICENSE). O logo, o avatar e os arquivos em `marca/` e `docs/img/` fazem parte da identidade da Kora e
acompanham a mesma licença, mas não devem ser usados para sugerir endosso de terceiros.

---

<p align="center">
  <a href="https://joaovitorsantos.com.br">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="docs/img/jovitor-cor.svg">
      <img src="docs/img/jovitor-tinta.svg" height="36" alt="Jovitor">
    </picture>
  </a>
</p>
<p align="center"><sub>Um produto <strong>Jovitor</strong>, por <a href="https://github.com/Joaovitor12j">João Vitor Santos</a>.</sub></p>
