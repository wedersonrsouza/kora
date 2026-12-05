# Changelog

Todas as mudanças relevantes do projeto ficam aqui. O formato segue o
[Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/) e as versões seguem o
[Versionamento Semântico](https://semver.org/lang/pt-BR/).

## [Não lançado]

### Adicionado

- Pré-configurações do provedor `openai` na aba Ajustes: *OpenAI* e *OpenCode Go* preenchem endereço,
  modelo, raciocínio e visão com um clique.
- Acesso recusado à interface web fica no log com host, IP e caminho. Pelo Cloudflare, a tela de erro diz o
  motivo: nome que chegou fora de `WEB_HOSTS`, pedido sem o token do Access, token recusado (equipe ou AUD)
  ou e-mail fora de `WEB_ALLOWED_USERS`.
- Interface web pela rede local e pelo Cloudflare Tunnel. `WEB_REDE_LOCAL=true` libera, sem login, quem vem de IP
  privado pelo IP do servidor ou por um nome de `WEB_HOSTS` (nomes estranhos são recusados contra DNS
  rebinding). Pelo Cloudflare, a Kora exige o token do Cloudflare Access e confere a assinatura com as chaves
  da equipe, a AUD (`CF_ACCESS_AUD`), o emissor (`CF_ACCESS_EQUIPE`) e a validade, e o e-mail precisa estar em
  `WEB_ALLOWED_USERS`. Os campos novos ficam em Ajustes. O compose publica a porta na rede
  (`KORA_WEB_ENDERECO`).
- Docker: `Dockerfile` e `compose.yaml` sobem o bot, o worker contínuo e a interface web (por exemplo, no
  Proxmox). O `.env` fica em `config/` (`KORA_ENV_FILE`), porque um arquivo montado sozinho não pode ser
  substituído e é assim que a aba Ajustes grava. Sem systemd, `KORA_RECARREGAR=1` faz o bot e o worker
  saírem quando o `.env` muda, e o Docker os sobe com as configurações novas. O worker atualiza o `yt-dlp` a
  cada partida. `kora-web --host` escolhe o endereço de escuta; no compose a porta só é publicada no
  127.0.0.1 do servidor.
- `kora.bat` para o Windows: sobe o bot, o worker e a interface web em janelas próprias e abre a interface;
  `kora.bat status` e `kora.bat parar`. Recusa subir se algum já estiver rodando (dois bots com o mesmo
  token disputam as mensagens).
- Filtro "Todas" em Plataforma, na galeria, como já existia em Categorias: tira o filtro de plataforma e mantém os outros.
- Capas: cada nota guarda a imagem principal do link em `_anexos/capas/<id>.webp` (reduzida a 640 px) e a aponta
  em `capa:` no frontmatter. A imagem vem da página (`og:image`), da miniatura do vídeo (YouTube, Instagram,
  TikTok), da foto do tweet, da imagem do post (LinkedIn, Reddit) ou do próprio print. A imagem é baixada, e não
  só apontada, porque os endereços do Instagram e do TikTok expiram. Sem imagem, a Kora gera uma capa SVG com a
  cor e o sigilo da categoria e o domínio do link; trocar a categoria refaz a cor. A galeria e o detalhe da
  interface web mostram a capa no lugar do sigilo. `kora-capas` dá capa às notas antigas.
- Posts do Reddit (`reddit.com`, `old.`/`new.`/`m.reddit.com`, `redd.it` e links curtos `/r/<sub>/s/…`): lidos
  pelo JSON público (`/comments/<id>.json`) em vez do extrator genérico, que quase não achava texto. A nota leva
  título, `u/autor (r/sub)`, data e o texto do post; post de link cita a página (`Link: …`), que é lida como nas
  legendas; vídeo é transcrito; imagem e galeria passam pelo OCR. Os 5 comentários principais (sem fixados,
  removidos e AutoModerator) viram a seção `## Comentários` quando nenhuma outra fonte trouxe texto. A URL
  canônica fica `https://www.reddit.com/r/<sub>/comments/<id>`: slug, comentário e rastreio não duplicam o post.
- Aviso no bot quando o Reddit não deixa ler o post (o JSON público costuma dar 403, e a Data API não libera
  mais apps novos fora de moderação): a resposta de nota sem texto, ou de falha definitiva, sugere mandar um
  print do post com o link na legenda.
- Reddit bloqueado ainda gera nota útil: o oEmbed oficial (`/oembed?url=…`, feito para sites incorporarem posts)
  responde quando o JSON e o `yt-dlp` não, e traz título, autor e subreddit. A nota sai sem o texto do post, e o
  bot continua sugerindo o print.
- Posts do LinkedIn como plataforma própria (`linkedin`). O texto vem do JSON-LD da página pública, sem login,
  com autor e data. Antes o extrator genérico repetia o post em "Legenda original" e "Conteúdo" e deixava
  sobras como "See more comments". Links `lnkd.in` do post viram o endereço real, lido da página de aviso
  de link externo. `/posts/<slug>-activity-<id>` e `/feed/update/urn:li:activity:<id>` são o mesmo post, com URL
  canônica `https://www.linkedin.com/feed/update/urn:li:activity:<id>`. A tela de login conta como bloqueio,
  e o bot sugere mandar um print.

### Corrigido

- Provedor `openai` com os modelos novos da OpenAI (GPT-5): todo pedido dava `400 Bad Request`, porque eles
  recusam `max_tokens` (pedem `max_completion_tokens`) e temperatura fora do padrão. O provedor lê a recusa,
  ajusta o parâmetro, tenta de novo e lembra o ajuste. Erros do servidor agora mostram a mensagem dele (ex.:
  chave errada, modelo inexistente) em vez de só o código.
- Bot no Docker: a vigia do `.env` deixava `PTBUserWarning` na partida e `Task was destroyed but it is
  pending!` a cada parada; agora é uma tarefa própria, cancelada quando o bot para. Oscilação da rede do
  Telegram (`Bad Gateway`, timeout) vira um aviso de uma linha em vez de traceback, já que a biblioteca tenta
  de novo sozinha.
- Telas anti-robô viravam nota: com o JSON bloqueado, o Reddit devolve uma página "Prove your humanity" e o título
  dela entrava como título do post (a IA ainda inventava um resumo). Páginas de bloqueio (Reddit, Cloudflare e
  afins) agora contam como falha; depois das tentativas, o bot avisa e, no Reddit, sugere mandar um print.
- Notas sem IA com modelos que raciocinam (`ProviderError: resposta truncada (max_tokens)`): o raciocínio gastava
  3 a 4 mil dos 4096 tokens da resposta antes do JSON. O limite do provedor `openai` passa a 16000, e o novo
  `OPENAI_RACIOCINIO` (aba Ajustes) manda `reasoning_effort`; com `none` o `hy4-flash-free` caiu de ~3.400 tokens
  de raciocínio e 25 s para 0 e 6 s por nota.
- Página com vídeo de fundo mudo deixava um traceback do Whisper (`IndexError`) no log: a Kora agora confere se
  o arquivo baixado tem faixa de áudio e, sem ela, só avisa numa linha e segue sem transcrição.
- Testes gravavam na fila real: o `settings` de `test_imagens.py` não definia `db_path`, e o padrão relativo
  `data/queue.sqlite` apontava para a fila de quem roda os testes na máquina da Kora (aparecia um item
  "Carrossel" falso). Agora cada teste roda numa pasta temporária (`tests/conftest.py`), com um teste de guarda.
- Provedor `openai` com o OpenCode Go: todo pedido dava `400 Bad Request`, porque o Go recusa chamadas sem o
  cabeçalho `x-opencode-session`. Agora, em endereços do `opencode.ai`, cada nota leva um id de sessão próprio
  (as tentativas de formato da mesma nota usam o mesmo id), e todo pedido se identifica como `kora/0.1` no
  `User-Agent`.
- O intervalo gravado pela interface deixava o timer dos lotes sem agendamento: o drop-in tinha dois
  resets (`OnActiveSec=` e `OnUnitInactiveSec=`) e cada um zera todos os `On*Sec` do timer, então o
  `OnActiveSec` sumia e a fila parava. Agora há um único reset antes dos valores.

### Adicionado

- Provedor `openai`: qualquer API no padrão OpenAI (OpenAI, OpenRouter, Groq, LM Studio, vLLM, llama.cpp
  server…), com endereço, modelo, chave opcional e visão configuráveis no `.env` e na aba Ajustes. Desce de
  `json_schema` para `json_object` e para o schema no prompt quando o servidor recusa o formato, e lembra o modo
  que funcionou; tira a cerca ```json das respostas.
- Prints e fotos enviados direto ao bot (como foto ou como arquivo de imagem): viram nota própria com o texto
  lido por OCR, a imagem guardada em `_anexos/` e, com `IMAGENS_VISAO`, a descrição do modelo de visão. A
  legenda vira título e descrição; links na legenda entram na fila como links. Repetidos são reconhecidos pelo
  `file_unique_id` do Telegram (`tg://print/<id>`). A fila ganha as colunas `arquivo_id` e `legenda`, criadas
  sozinhas em bancos antigos.
- Imagens de carrosséis como referência: uma palavra (`ref`, `imagem`…) junto do link guarda as imagens na
  nota (`## Imagens`, em `_anexos/<id>/`); reenviar um link já salvo com a palavra refaz a nota. O OCR com
  pouco texto guarda as imagens sozinho.
- Posts de foto e carrosséis (Instagram, TikTok `/photo/`, X): a Kora baixa as imagens, lê o texto com OCR
  local (RapidOCR) e o usa no resumo; as imagens são descartadas. Modelo de visão opcional
  (`IMAGENS_VISAO`) para imagens sem texto; cookies do Instagram opcionais (`IMAGENS_COOKIES`).
- Conferência do agendamento: ao salvar o intervalo, a interface confere no systemd se os dois gatilhos
  existem e acusa o defeito; o `/status` do bot avisa "Agendamento quebrado" em vez de só "indisponível".

## [0.2.0] - 2026-10-20

Interface web local, com acesso de fora pelo Tailscale, e correção do timer dos lotes.

### Adicionado

- **Interface web local** (`kora-web`, em `http://127.0.0.1:8765`, serviço `kora-web.service`):
  - **Salvos:** galeria com busca ao digitar, filtros (categoria, plataforma, período, tag), painel de detalhes
    e troca de categoria.
  - **Fila:** em andamento, aguardando, falhas e notas sem IA, com "Processar agora".
  - **Ajustes:** provedor e modelo de IA com teste de conexão, chaves de API (só gravação), intervalo dos lotes,
    transcrição, limites e categorias. Salvar reescreve o `.env`, o drop-in do timer e reinicia o bot.
- **Acesso de fora pelo Tailscale** (`WEB_HOSTS` e `WEB_ALLOWED_USERS`): a interface web aceita hosts da lista, só
  de usuários autorizados (login do `tailscale serve`). Aviso no topo para quem entra de fora; a lista de quem pode
  entrar só se muda no computador da Kora. Configurável na seção "Acesso de fora" dos Ajustes.
- Categorias configuráveis: passam a ser lidas de `data/categorias.json` (as de fábrica continuam como padrão).

### Corrigido

- **Fila parada por dias:** `kora-worker.timer` usava `OnBootSec`; se o timer reiniciasse com o computador ligado há
  mais de 1 h, o gatilho já tinha passado e o `OnUnitInactiveSec` nunca começava, então nenhum lote rodava. Agora usa
  `OnActiveSec` (o primeiro lote sai 1 h depois de o timer iniciar). Quem já instalou deve rodar `deploy/install.sh`
  de novo.

### Documentação

- Tailscale Serve passa a usar `--https=10000` no exemplo, porque a 443 e a 8443 costumam estar ocupadas.

## [0.1.0] - 2026-10-17

Primeira versão: o fluxo completo funciona, do link no Telegram até a nota no Obsidian.

### Adicionado

- **Bot do Telegram** (long polling), restrito a um único chat. Os links entram numa fila SQLite, sem
  repetição (URL canônica, com links encurtados resolvidos e parâmetros de rastreio removidos).
- **Extração de conteúdo**
  - `yt-dlp` com impersonação de navegador (Instagram Reels, TikTok, X, YouTube).
  - Texto completo de tweets longos pela API pública do FixTweet.
  - Posts de foto do Instagram pelas tags públicas da página.
  - Artigos e páginas comuns com `trafilatura`.
- **Transcrição local** com `faster-whisper` (modelo `small`, CPU): usa a legenda do próprio site quando
  existe, baixa só o áudio quando não existe e apaga o arquivo em seguida. Vídeos acima de
  `MAX_AUDIO_MINUTES` ficam só com a legenda.
- **Categorização com IA** com provedores `anthropic`, `deepseek` e `ollama` (um ativo por vez, via
  `LLM_PROVIDER`). A IA devolve título, resumo, pontos-chave, categoria e tags em JSON validado, com 10
  categorias fixas e uma regra de desempate.
- **Notas no Obsidian** em `Referencias/Salvos/<categoria>/`, com frontmatter, resumo, pontos-chave,
  legenda original e transcrição em bloco recolhido. Sem IA disponível, a nota fica em `_inbox/` com
  `status: pendente`.
- **Comandos do bot:** `/buscar` (todos os termos, sem acento), `/status` e `/processar`; correção de
  categoria respondendo `categoria: X` ao aviso do bot.
- **`kora-reclassify`:** reprocessa as notas pendentes, preservando a data de criação e categorias
  definidas à mão.
- **Índice `Salvos.md`** com consultas Dataview, criado uma única vez no vault.
- **Execução automática** no `systemd --user`: bot sempre ligado; worker em lotes (`kora-worker --once`)
  disparados por timer, 1 hora depois de ligar o computador e 8 horas após o fim de cada lote; timer diário
  que atualiza o `yt-dlp`; `deploy/install.sh` para instalar e remover.
- **Retentativas:** 3 tentativas com espera crescente; depois disso o item fica como `falhou` e o bot avisa.
- **Logs** sem o token do bot (as bibliotecas de HTTP ficam silenciadas) e batimento do worker contínuo.
- **README** completo, com imagens e os próximos passos.

### Limitações conhecidas

- Os avisos "salvo em …" chegam quando o lote roda (até 8 horas); `/processar` roda um lote na hora.
- O Telegram guarda mensagens não lidas por 24 horas: com o bot parado por mais tempo, links se perdem.
- Carrossel `/photo/` do TikTok não é suportado; o YouTube pode exigir login (anti-bot).
- Só o Ollama foi validado de ponta a ponta com um provedor real; Anthropic e DeepSeek estão cobertos por
  testes com respostas simuladas.
- Um provedor de IA por vez, sem fallback automático.

[0.1.0]: https://github.com/Joaovitor12j/kora/releases/tag/v0.1.0
