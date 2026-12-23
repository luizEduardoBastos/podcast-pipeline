---
title: "Pipeline de IA para podcast na AWS: guia de implementação"
subtitle: "Versão 2 · Dezembro de 2026 · @Luiz"
---

# Visão geral

Uma nota `.txt` ou `.md` enviada ao S3 vira um episódio de podcast em MP3, com dois apresentadores, publicado num feed RSS. Tudo roda sem servidores e é criado por código (AWS CDK em Python).

O fluxo tem quatro blocos:

1. **Ingestão:** a nota cai no bucket `notes-input` e o evento de criação dispara o pipeline.
2. **Orquestração:** uma máquina de estados do Step Functions chama quatro Lambdas em sequência: validar a nota, gerar o roteiro (Bedrock), sintetizar o áudio (Polly) e publicar o episódio.
3. **Armazenamento e distribuição:** o MP3 vai para `podcast-audio`, os metadados para a tabela DynamoDB `episodes` e o feed para `feed.xml`. O CloudFront entrega o áudio e o feed aos apps de podcast.
4. **Transversais:** roles IAM de privilégio mínimo, logs e alarmes no CloudWatch e toda a infraestrutura no CDK.

```
nota.md ─► S3 notes-input ─► EventBridge ─► Step Functions
                                              │
            ┌─────────────────────────────────┘
            ▼
   a. Validar ─► b. Roteiro (Bedrock) ─► c. Áudio (Polly) ─► d. Publicar
                      │                        │                  │
                  S3 work                S3 podcast-audio   DynamoDB + S3 feed
                                               └──── CloudFront ──┘
                                                         │
                                                  Apps de podcast

   Qualquer falha (depois das novas tentativas) ─► DLQ ─► Alarme ─► e-mail
```

O diagrama original precisou de quatro ajustes para funcionar, e este guia já os incorpora:

| Como estava no diagrama | Por que não funciona | Como fica aqui |
|---|---|---|
| Notificação do S3 chama o Step Functions | Notificações nativas do S3 só têm como destino Lambda, SQS ou SNS | Notificações do S3 via EventBridge, com a máquina de estados como alvo (Passo 17) |
| Polly gera o diálogo de duas vozes | Cada chamada ao Polly usa uma única voz | Uma chamada por fala, com a voz do apresentador, e os MP3s concatenados (Passo 14) |
| `StartSpeechSynthesisTask` devolve o áudio | A tarefa é assíncrona e grava no S3 depois | `SynthesizeSpeech` síncrono, trecho a trecho, dentro da Lambda (Passo 14) |
| A fila DLQ envia o alerta ao SNS | O SQS não publica no SNS sozinho | Alarme do CloudWatch sobre a fila, com ação no SNS (Passo 18) |

## O que mudou nesta versão

- **Parte 1 (nova):** como preparar o seu computador do zero, com todas as instalações, e conectar a AWS CLI com `aws login`.
- **Parte 3 (nova):** como abrir o projeto pronto, configurar, testar e publicar o código no GitHub (commit e push).
- **Parte 5 (nova):** deploy pelo computador e **deploy automático pelo GitHub Actions** a cada push, sem guardar chave de acesso.
- **Parte 6 (nova):** como apresentar o projeto no portfólio e no LinkedIn, custos e como desligar tudo.
- **O código vem pronto** no repositório `podcast-pipeline` (o arquivo .zip). A Parte 4 explica cada peça e aponta o arquivo correspondente, em vez de pedir que você digite o código.
- **Bedrock atualizado:** a página *Model access* foi retirada pela AWS. A liberação do Claude agora é feita pelo catálogo de modelos (Passo 5).
- **Já preenchidos:** região `us-east-1`, vozes Camila e Leo e o e-mail fora do repositório público.

## Glossário rápido

| Termo | O que é |
|---|---|
| **Terminal** | Janela onde você digita comandos. No Windows, o *PowerShell* ou o terminal do VS Code; no Mac, o app *Terminal* ou o terminal do VS Code. |
| **Repositório (repo)** | A pasta do projeto com o histórico de todas as mudanças, controlada pelo Git. |
| **Commit** | Uma "foto" do projeto num momento, com uma mensagem explicando o que mudou. Fica só no seu computador. |
| **Push** | Envia os seus commits para o GitHub (a nuvem do código). |
| **Deploy** | Cria ou atualiza os recursos na AWS a partir do código (`cdk deploy`). |
| **Stack** | O conjunto de recursos da AWS que o CDK cria junto (aqui, `PodcastPipeline`). |
| **Ambiente virtual (.venv)** | Uma pasta com as bibliotecas Python só deste projeto, sem misturar com o resto do computador. |

# Parte 1 · Preparar o computador

## Passo 1 · Contas

1. **AWS:** você já tem uma conta e o usuário IAM `luiz-aws-admin`, com permissão de administrador. Ative a MFA (autenticação em dois fatores) nesse usuário e no usuário root: no console, clique no seu nome no canto superior direito, depois em **Security credentials** e em **Assign MFA device**.
2. **GitHub:** crie uma conta gratuita em github.com, se ainda não tiver. Use um nome de usuário profissional, porque ele aparece no link do portfólio (`github.com/<usuario>/podcast-pipeline`).

## Passo 2 · Instalar as ferramentas

| Ferramenta | Para que serve | Versão mínima |
|---|---|---|
| VS Code | Editor de código, com terminal embutido | qualquer recente |
| Git | Controle de versões (commits) | 2.28 |
| GitHub CLI (`gh`) | Login no GitHub e criação do repositório pelo terminal | qualquer recente |
| Python | Linguagem do CDK e das Lambdas | 3.12 |
| Node.js | O CLI do CDK roda em Node | 20 |
| AWS CLI | Comandos da AWS, inclusive o `aws login` | 2.32 |
| AWS CDK | Cria a infraestrutura a partir do código | 2.x |

**No Windows**, abra o **PowerShell** (menu Iniciar → digite *PowerShell*) e rode, um por vez:

```powershell
winget install -e --id Microsoft.VisualStudioCode
winget install -e --id Git.Git
winget install -e --id GitHub.cli
winget install -e --id Python.Python.3.13
winget install -e --id OpenJS.NodeJS.LTS
winget install -e --id Amazon.AWSCLI
```

Depois, **feche e abra o PowerShell de novo** (para ele enxergar os programas novos) e rode:

```powershell
npm install -g aws-cdk
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

O segundo comando permite ativar o ambiente virtual do Python mais adiante. Responda **S** se ele perguntar.

**No Mac**, instale o Homebrew seguindo as instruções de brew.sh, abra o app **Terminal** e rode:

```bash
brew install --cask visual-studio-code
brew install git gh python@3.13 node awscli
npm install -g aws-cdk
```

**Conferência:** cada comando abaixo responde com um número de versão.

```bash
git --version
gh --version
python --version      # no Mac: python3 --version
node --version
aws --version         # precisa ser 2.32 ou maior
cdk --version
```

## Passo 3 · Conectar o computador à AWS

O `aws login` usa o mesmo login do console para dar ao terminal credenciais temporárias. Nenhuma chave fica salva no computador.

1. No navegador, entre no console da AWS com o usuário `luiz-aws-admin`.
2. No terminal, rode:

    ```bash
    aws login
    ```

3. Se ele perguntar a região, digite `us-east-1`.
4. O navegador abre sozinho. Escolha a sessão do `luiz-aws-admin` e volte ao terminal.
5. Teste:

    ```bash
    aws sts get-caller-identity
    ```

**Conferência:** a resposta mostra `"Arn": "arn:aws:iam::<sua conta>:user/luiz-aws-admin"`.

As credenciais valem por até 12 horas. Quando expirarem, rode `aws login` de novo.

> **Por que deu erro no CloudShell?** O `aws login` devolve a resposta para o próprio computador (o endereço `127.0.0.1`). O CloudShell roda num servidor da AWS, então a resposta não chega até ele. No CloudShell o login nem é necessário, porque ele já entra autenticado.

## Passo 4 · Configurar o Git e o GitHub

```bash
git config --global user.name "Seu Nome"
git config --global user.email "o-email-da-sua-conta-github@exemplo.com"
gh auth login
```

No `gh auth login`, escolha **GitHub.com**, depois **HTTPS**, responda **Yes** para autenticar o Git e escolha **Login with a web browser**. Copie o código que aparecer e cole na página que abrir.

**Conferência:** `gh auth status` mostra *Logged in to github.com*.

# Parte 2 · Preparar a conta AWS

## Passo 5 · Região e acesso ao modelo no Bedrock

**Região.** Use `us-east-1` (Norte da Virgínia) para tudo: ela tem o Bedrock, os modelos Claude e as vozes generativas do Polly. No console, confira no canto superior direito que está escrito **United States (N. Virginia)**.

**Liberar o Claude.** A AWS liberou o acesso automático à maioria dos modelos do Bedrock e retirou a antiga página *Model access*. Para os modelos da Anthropic (Claude), ainda é preciso preencher uma vez o formulário de primeiro uso:

1. No console, abra o **Amazon Bedrock** e clique em **Models** no menu da esquerda.
2. Clique em **Claude Sonnet 5.5**, depois em **Open in workbench**.
3. Se aparecer o formulário de caso de uso, preencha. Por exemplo: "Gerar roteiros de podcast a partir das minhas anotações pessoais", com o link do seu GitHub ou LinkedIn como site. Envie.
4. Mande uma mensagem de teste no workbench, como "Diga oi". Fazer essa primeira chamada com o seu usuário administrador também conclui a assinatura do modelo, e depois a Lambda consegue usá-lo.

**Copiar o ID do modelo.** No terminal:

```bash
aws bedrock list-inference-profiles --region us-east-1 --query "inferenceProfileSummaries[?contains(inferenceProfileId,'anthropic')].inferenceProfileId" --output table
```

Procure o ID do modelo que você escolheu. Ele deve ser parecido com `us.anthropic.claude-sonnet-5-5`, mas use exatamente o que aparecer na lista. Você vai colocá-lo no `config.json` no Passo 9.

**Conferência:** teste a chamada pelo terminal, trocando o ID se o seu for diferente:

```bash
aws bedrock-runtime converse --region us-east-1 --model-id us.anthropic.claude-sonnet-5-5 --messages "[{\"role\":\"user\",\"content\":[{\"text\":\"Diga oi em uma frase.\"}]}]" --query "output.message.content[0].text"
```

Se voltar uma frase, o modelo está liberado.

## Passo 6 · Vozes do Polly

As vozes generativas em português do Brasil disponíveis hoje são **Camila** (feminina), **Carolina** (feminina) e **Leo** (masculino). Para conferir:

```bash
aws polly describe-voices --region us-east-1 --engine generative --language-code pt-BR --query "Voices[].{Id:Id,Genero:Gender}" --output table
```

O projeto já vem com **Camila** para a apresentadora A (Ana) e **Leo** para o apresentador B (Bruno). Se preferir outras vozes, troque no `config.json`.

# Parte 3 · Criar o projeto e publicar no GitHub

## Passo 7 · Abrir o projeto no VS Code

1. Crie uma pasta para seus projetos, por exemplo `Documentos/projetos`.
2. Descompacte o arquivo `podcast-pipeline.zip` dentro dela. O resultado deve ser `Documentos/projetos/podcast-pipeline/`, com o `app.py` direto dentro.
3. Abra o VS Code, clique em **File → Open Folder** e escolha a pasta `podcast-pipeline`.
4. Abra o terminal do VS Code: menu **Terminal → New Terminal** (ou Ctrl+\`). Todos os comandos daqui em diante rodam nesse terminal, já dentro da pasta do projeto.

O que tem no projeto:

```
podcast-pipeline/
├── app.py                          # ponto de entrada do CDK
├── config.json                     # região, modelo, vozes, dados do programa
├── config.local.example.json       # modelo do arquivo com o seu e-mail
├── cdk.json                        # diz ao CDK como rodar o app
├── requirements.txt                # bibliotecas do CDK
├── requirements-dev.txt            # bibliotecas dos testes
├── podcast_pipeline/
│   ├── podcast_pipeline_stack.py   # toda a infraestrutura (Partes 4 e 5)
│   ├── github_deploy_stack.py      # role para o deploy automático (Passo 25)
│   └── config.py                   # lê as configurações
├── lambdas/
│   ├── validar_nota/app.py         # Passo 12
│   ├── gerar_roteiro/app.py        # Passo 13
│   ├── sintetizar_audio/app.py     # Passo 14
│   └── publicar_episodio/app.py    # Passo 15
├── tests/                          # testes das Lambdas, sem AWS
├── exemplos/nota-exemplo.md        # nota para o primeiro teste
├── docs/GUIA.md                    # este guia
├── .github/workflows/pipeline.yml  # testes + deploy automático
├── .gitignore                      # o que NÃO vai para o GitHub
└── README.md                       # a vitrine do projeto no GitHub
```

> **Preferiu começar do zero?** O projeto foi criado com `cdk init app --language python` e depois reorganizado nessas pastas. Você pode rodar esse comando numa pasta vazia e copiar os arquivos do zip por cima. O resultado é o mesmo.

## Passo 8 · Ambiente Python e testes

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
```

**Mac:**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
```

Depois de ativar, o terminal mostra `(.venv)` no começo da linha. Sempre que abrir um terminal novo para este projeto, rode de novo só a linha de ativação.

Agora rode os testes das Lambdas. Eles simulam a AWS e não gastam nada:

```bash
pytest
```

**Conferência:** a última linha mostra `16 passed`.

O VS Code pode perguntar se quer usar o ambiente `.venv` do projeto. Responda **Yes**.

## Passo 9 · Configurar o projeto

**1. Seu e-mail (não vai para o GitHub).** Copie o arquivo de exemplo:

```bash
cp config.local.example.json config.local.json     # Windows: copy config.local.example.json config.local.json
```

Abra o `config.local.json` no VS Code e troque `seu-email@exemplo.com` pelo seu e-mail. Ele recebe os alertas de falha e aparece no feed, porque o Spotify e a Apple confirmam que o podcast é seu por ele. O `.gitignore` impede que esse arquivo vá para o GitHub.

**2. As configurações públicas** ficam no `config.json`:

| Campo | O que é | Valor inicial |
|---|---|---|
| `regiao` | Região de todos os recursos | `us-east-1` |
| `model_id` | ID do modelo do Passo 5 | `us.anthropic.claude-sonnet-5-5` |
| `max_tokens` | Tamanho máximo do roteiro | `8000` (cerca de 20 a 30 minutos) |
| `voz_a`, `voz_b` | Vozes do Polly | `Camila`, `Leo` |
| `nome_a`, `nome_b` | Nomes ditos no áudio | `Ana`, `Bruno` |
| `podcast_titulo`, `podcast_descricao`, `podcast_autor`, `podcast_categoria` | Dados do programa no feed | preencha a gosto |
| `podcast_site` | Site do programa | vazio = usa o endereço do CloudFront |
| `apagar_dados_no_destroy` | `true` apaga buckets e tabela no `cdk destroy` | `false` |
| `github_repo` | `usuario/podcast-pipeline`, para o deploy automático | vazio até o Passo 25 |

Use o `model_id` exato que apareceu no Passo 5.

**3. Bootstrap do CDK** (uma vez por conta e região). Ele cria na AWS a estrutura que o CDK usa para fazer deploys:

```bash
aws sts get-caller-identity --query Account --output text
cdk bootstrap aws://<NUMERO_DA_CONTA>/us-east-1
```

Troque `<NUMERO_DA_CONTA>` pelo número que o primeiro comando mostrou.

**Conferência:** rode `cdk synth --quiet`. Ele deve terminar sem erro. Se aparecer *Falta o seu e-mail*, revise o `config.local.json`.

## Passo 10 · Primeiro commit e push para o GitHub

```bash
git init -b main
git add .
git status
```

Leia a lista do `git status` antes de seguir: **o `config.local.json` e a pasta `.venv` não podem aparecer**. Se aparecerem, o `.gitignore` não está na pasta do projeto.

```bash
git commit -m "Pipeline de IA para podcast: infraestrutura CDK, 4 Lambdas e testes"
gh repo create podcast-pipeline --public --source=. --remote=origin --push
```

O último comando cria o repositório no GitHub e envia o seu commit para lá. Use `--private` em vez de `--public` se quiser deixar o repositório fechado até terminar.

**Conferência:** abra `github.com/<seu-usuario>/podcast-pipeline`. O README aparece com o diagrama da arquitetura, e a aba **Actions** mostra o workflow `pipeline` rodando os testes (o deploy automático fica desligado até o Passo 25).

# Parte 4 · Como o pipeline funciona

Esta parte explica cada peça do código que você já tem. Os trechos estão em `podcast_pipeline/podcast_pipeline_stack.py`, marcados com o número do passo, e nas pastas de `lambdas/`. Cada passo termina com uma conferência que você faz depois do deploy (Parte 5).

## Passo 11 · Armazenamento: buckets S3 e tabela DynamoDB

São quatro buckets privados e uma tabela. O quarto bucket (`work`) não aparecia no diagrama: ele guarda o roteiro em JSON entre os passos, porque o Step Functions limita cada mensagem a 256 KB.

| Recurso | Para que serve | Detalhe importante |
|---|---|---|
| `notes-input` | Recebe as notas | EventBridge ligado (gatilho do Passo 17) |
| `work` | Roteiros intermediários | Apaga arquivos com mais de 30 dias |
| `podcast-audio` | MP3 dos episódios e a capa | Lido só pelo CloudFront |
| `feed` | `feed.xml` (RSS) | Lido só pelo CloudFront |
| `episodes` (DynamoDB) | Metadados de cada episódio | Chave `episodeId`, cobrança sob demanda |

Atributos que a tabela guarda (o DynamoDB não exige esquema, só a chave): `episodeId`, `titulo`, `descricao`, `publicadoEm` (data ISO 8601), `audioKey`, `audioUrl`, `tamanhoBytes` (o RSS exige o tamanho) e `notaKey`.

Por padrão, `cdk destroy` **não** apaga buckets nem tabela, para não perder episódios publicados. Em ambiente de teste, ponha `"apagar_dados_no_destroy": true` no `config.json`.

**Conferência:** no console do S3, o bucket que começa com `podcastpipeline-notesinput` mostra **Amazon EventBridge: On** em *Properties*.

## Passo 12 · Lambda a: validar a nota

Arquivo: `lambdas/validar_nota/app.py`.

A primeira Lambda barra arquivos que não devem virar episódio e cria o identificador do episódio. Quando a nota é inválida, ela lança o erro `NotaInvalida`, que o Step Functions manda direto para a DLQ sem novas tentativas (Passo 16).

Regras (ajuste à vontade): extensão `.txt` ou `.md`; até 1 MB, em UTF-8; entre 200 e 40.000 caracteres (cerca de 3 a 40 minutos de áudio, a depender do roteiro).

O `episodeId` combina o nome do arquivo com o ETag (uma impressão digital do conteúdo). Se a mesma nota for enviada duas vezes, o ID se repete e o episódio é sobrescrito em vez de duplicado.

Todas as Lambdas são criadas pelo mesmo helper `funcao(...)` no stack: Python 3.13, logs com retenção de 30 dias, tracing do X-Ray e uma role IAM própria, que só recebe as permissões concedidas com `grant_*`.

**Conferência:** no console da Lambda, abra a função `ValidarNota`, aba **Test**, e rode com `{"bucket": "<BucketDeNotas>", "key": "nota-exemplo.md"}` depois de subir a nota de exemplo. A resposta traz `episodeId` e `titulo`.

## Passo 13 · Lambda b: gerar o roteiro com o Bedrock

Arquivo: `lambdas/gerar_roteiro/app.py`.

Esta Lambda transforma a nota num diálogo entre dois apresentadores e grava o resultado como JSON no bucket `work`. Pedir JSON estruturado é o que torna o passo seguinte simples, porque cada fala já vem marcada com quem a diz:

```json
{
  "titulo": "Título do episódio",
  "descricao": "Resumo de 1 a 3 frases para o app de podcast",
  "falas": [
    {"apresentador": "A", "texto": "Olá, bem-vindos ao..."},
    {"apresentador": "B", "texto": "Hoje a gente vai falar de..."}
  ]
}
```

O prompt de sistema (a variável `SISTEMA`) define as regras: só fatos da nota, tom de conversa, sem emojis nem markdown, abertura e despedida, e falas de no máximo 1.500 caracteres.

Pontos de atenção:

- `max_tokens` de 8.000 cobre episódios de 20 a 30 minutos. Se o JSON vier cortado (o erro aparece como `RoteiroInvalido`), aumente no `config.json`.
- `RoteiroInvalido` merece uma nova tentativa, porque o modelo responde diferente a cada chamada. O Passo 16 configura duas.
- Para revisar o roteiro antes do áudio, abra `roteiros/<episodeId>.json` no bucket `work`.

**Conferência:** o JSON salvo no `work` tem falas alternando entre A e B.

## Passo 14 · Lambda c: sintetizar o áudio com o Polly

Arquivo: `lambdas/sintetizar_audio/app.py`.

Esta Lambda gera a fala de cada trecho com a voz do respectivo apresentador e junta tudo num MP3 único no bucket `podcast-audio`. Aqui entram dois dos ajustes ao diagrama:

- **Duas vozes = várias chamadas.** Cada chamada ao Polly usa uma voz só, então o código faz uma chamada por fala e concatena os pedaços na ordem do roteiro.
- **Síncrono em vez de `StartSpeechSynthesisTask`.** A tarefa assíncrona grava no S3 minutos depois e exigiria um laço de espera na máquina de estados para cada fala. O `SynthesizeSpeech` devolve o áudio na hora e deixa o fluxo linear. O engine generativo aceita até 3.000 caracteres por chamada, por isso o roteiro limita o tamanho das falas e o código ainda quebra o que passar de 2.500.

Pontos de atenção:

- Concatenar MP3 por bytes funciona porque todos os pedaços têm o mesmo formato e a mesma taxa de amostragem (24 kHz). Para normalizar o volume ou inserir vinheta e pausas, seria preciso o `ffmpeg` numa Lambda layer.
- Um episódio de 60 falas leva poucos minutos. Se passar de 10 minutos, paralelize as chamadas com `concurrent.futures.ThreadPoolExecutor`, guardando o resultado pelo índice da fala para manter a ordem.
- Se o Polly recusar a combinação de voz, engine e idioma, corrija o `config.json`. Uma nova tentativa não resolve.

**Conferência:** baixe o MP3 de `podcast-audio/episodios/` e escute as duas vozes se alternando.

## Passo 15 · Lambda d: publicar o episódio

Arquivo: `lambdas/publicar_episodio/app.py`.

A última Lambda grava os metadados no DynamoDB e recria o `feed.xml` inteiro a partir da tabela. Recriar o feed a cada episódio é mais simples e seguro do que editar o XML existente. Se um episódio for reprocessado, a data de publicação original é mantida.

Os dados fixos do programa (título, descrição, autor, e-mail, categoria, site) vêm do `config.json` e do `config.local.json`.

A capa deve ser um JPG quadrado entre 1.400 e 3.000 pixels (exigência do Apple Podcasts), enviada como `capa.jpg` na raiz do bucket `podcast-audio` (Passo 21).

Sobre o cache: o CloudFront serve o `feed.xml` sem cache, então o app de podcast vê o episódio novo na hora. O MP3 nunca muda e fica em cache por um ano.

**Conferência:** depois do primeiro episódio, há um item na tabela `episodes` e um `feed.xml` no bucket `feed`.

## Passo 16 · Máquina de estados no Step Functions

A máquina encadeia as quatro Lambdas, repete o que pode dar certo numa nova tentativa e manda o resto para a DLQ. Política de novas tentativas, na ordem em que é avaliada:

| Erro | Novas tentativas | Por quê |
|---|---|---|
| `NotaInvalida` | 0 | A nota continua inválida; vai direto para a DLQ |
| `RoteiroInvalido` | 2, com 5 s de espera | O modelo responde diferente a cada chamada |
| Qualquer outro (`States.ALL`) | 3, com espera de 10 s, 20 s e 40 s | Limites de taxa e falhas passageiras do Bedrock, do Polly ou do S3 |

Como os dados passam de um estado ao seguinte:

1. A máquina recebe `{"bucket", "key"}` do EventBridge (Passo 17).
2. Cada Lambda devolve tudo o que recebeu mais os campos novos: `episodeId` e `titulo`, depois `roteiroKey` e `descricao`, depois `audioKey` e `tamanhoBytes`.
3. Em caso de falha, o `Catch` guarda o erro em `$.erro` sem apagar a entrada, e a mensagem na DLQ traz a nota que falhou e o motivo.

A máquina tem limite de 30 minutos por execução e registra os erros em log.

**Conferência:** no console do Step Functions, abra a máquina, clique em **Start execution** com `{"bucket": "<BucketDeNotas>", "key": "nota-exemplo.md"}` e veja os quatro passos ficarem verdes no gráfico.

## Passo 17 · Gatilho: S3 → EventBridge → Step Functions

Uma regra do EventBridge escuta os eventos *Object Created* do `notes-input` e inicia uma execução da máquina para cada nota nova. Este é o primeiro ajuste ao diagrama: as notificações nativas do S3 não chamam o Step Functions, mas o EventBridge chama.

- O filtro por sufixo ignora pastas vazias e outros arquivos. Ele diferencia maiúsculas de minúsculas: `NOTA.MD` não dispara. Use nomes em minúsculas.
- Cada upload gera uma execução. Subir dez notas de uma vez cria dez execuções em paralelo, o que pode esbarrar nos limites de taxa do Bedrock e do Polly. As novas tentativas absorvem picos pequenos.

**Conferência:** suba uma nota e, em menos de um minuto, uma execução nova aparece no console do Step Functions.

## Passo 18 · Falhas: DLQ, alarme e e-mail

Um alarme do CloudWatch observa a DLQ e avisa por e-mail via SNS assim que chega uma mensagem. Este é o quarto ajuste: o SQS não publica no SNS sozinho, então a seta "alerta" do diagrama vira esse alarme.

Como usar no dia a dia:

1. Depois do primeiro deploy, a AWS manda o e-mail *AWS Notification - Subscription Confirmation*. Clique em **Confirm subscription**. Sem isso, nenhum alerta chega.
2. Quando um alerta chegar, abra a fila no console do SQS, clique em **Send and receive messages** e depois em **Poll for messages**. A mensagem traz a nota (`key`) e o erro (`erro.Error` e `erro.Cause`).
3. Corrija a causa e reenvie a nota com o mesmo nome. O `episodeId` se repete, então nada é duplicado.
4. Apague a mensagem da fila. Enquanto houver mensagem, o alarme fica em *In alarm* e não avisa de novo.

**Conferência:** o teste 3 do Passo 22.

## Passo 19 · Distribuição com o CloudFront

Uma distribuição CloudFront entrega o MP3, a capa e o `feed.xml` por HTTPS, e só ela consegue ler os buckets (Origin Access Control). A URL do feed que sai daqui é a que você cadastra nos apps de podcast.

| Caminho | Origem | Cache |
|---|---|---|
| `/feed.xml` | bucket `feed` | Desligado: episódio novo aparece na hora |
| Todo o resto (`/episodios/*.mp3`, `/capa.jpg`) | bucket `podcast-audio` | Ligado, padrão otimizado |

- A classe de preço inclui os pontos de presença da América do Sul. As classes mais baratas deixam o Brasil de fora.
- **Domínio próprio (opcional):** crie um certificado no ACM em `us-east-1`, passe `domain_names` e `certificate` à distribuição e aponte o DNS. Faça isso antes de cadastrar o feed nos apps, porque trocar a URL depois exige redirecionamento.

**Conferência:** abra `<CdnUrl>/capa.jpg` no navegador depois do Passo 21. Abrir o bucket direto pela URL do S3 deve dar *Access Denied*.

## Passo 20 · Observabilidade e permissões

Cada Lambda tem logs com retenção de 30 dias e tracing do X-Ray, e a máquina registra os erros. Um segundo alarme, `podcast-ExecucoesFalhas`, cobre o que a DLQ não pega: uma execução que estoura os 30 minutos ou é abortada à mão.

Para investigar uma falha, use, nesta ordem:

1. **Console do Step Functions:** a execução mostra qual passo falhou, a entrada e o erro.
2. **CloudWatch Logs:** o grupo `/aws/lambda/...` da Lambda que falhou traz o erro completo.
3. **X-Ray:** mostra quanto tempo cada chamada ao Bedrock, ao Polly e ao S3 levou.

Permissões (privilégio mínimo):

| Role | Pode | Não pode |
|---|---|---|
| Validar nota | Ler `notes-input` | Escrever em qualquer lugar |
| Gerar roteiro | Ler `notes-input`, escrever em `work`, `bedrock:InvokeModel` | Tocar no áudio, no feed ou na tabela |
| Sintetizar áudio | Ler `work`, escrever em `podcast-audio`, `polly:SynthesizeSpeech` | Ler notas, chamar o Bedrock |
| Publicar episódio | Ler e escrever na tabela `episodes`, escrever em `feed` | Ler notas ou roteiros |
| Máquina de estados | Invocar as 4 Lambdas, enviar à DLQ | Acessar dados diretamente |
| Regra do EventBridge | Iniciar a máquina, enviar à DLQ | Qualquer outra coisa |
| Deploy do GitHub (Passo 25) | Assumir as roles `cdk-*` do bootstrap | Qualquer outra coisa |

Depois que tudo funcionar, troque o `resources=["*"]` do Bedrock pelos ARNs do inference profile e dos modelos por trás dele. O Polly não tem ARN por voz, então o `*` dele fica.

**Conferência:** no console do CloudWatch, em **Alarms**, aparecem `podcast-MensagensNaDLQ` e `podcast-ExecucoesFalhas` no estado OK.

# Parte 5 · Subir para a nuvem

## Passo 21 · Primeiro deploy pelo computador

Com o terminal do VS Code aberto na pasta do projeto e o `(.venv)` ativo:

```bash
cdk diff                       # mostra tudo o que vai ser criado
cdk deploy PodcastPipeline     # confirme as mudanças de IAM com "y"
```

O primeiro deploy leva de 5 a 10 minutos, quase tudo por causa do CloudFront. No final, o terminal mostra as **saídas (Outputs)**. Copie-as para um arquivo de anotações:

| Saída | Para que serve |
|---|---|
| `FeedUrl` | Endereço do podcast, que vai nos apps |
| `CdnUrl` | Endereço base do áudio e da capa |
| `BucketDeNotas` | Onde você sobe as notas |
| `BucketDeAudio` | Onde fica o MP3 e a capa |
| `BucketDeTrabalho` | Onde ficam os roteiros |
| `MaquinaArn` | Identificador da máquina de estados |
| `FilaDLQUrl` | Endereço da fila de falhas |

Em seguida:

1. Confirme a assinatura do e-mail do SNS (Passo 18).
2. Suba a capa (JPG quadrado, 1.400 a 3.000 px):

    ```bash
    aws s3 cp capa.jpg s3://<BucketDeAudio>/capa.jpg
    ```

## Passo 22 · Testes de ponta a ponta

Suba a nota de exemplo:

```bash
aws s3 cp exemplos/nota-exemplo.md s3://<BucketDeNotas>/
```

Para acompanhar pelo terminal:

```bash
aws stepfunctions list-executions --state-machine-arn <MaquinaArn> --max-results 5
aws sqs receive-message --queue-url <FilaDLQUrl> --max-number-of-messages 5
```

E abra a `FeedUrl` no navegador para ver o feed.

| # | Cenário | Como provocar | Resultado esperado |
|---|---|---|---|
| 1 | Caminho feliz | Subir a `nota-exemplo.md` | Execução *Succeeded*, MP3 em `episodios/`, item na tabela, episódio no `feed.xml` |
| 2 | Mesma nota de novo | Repetir o teste 1 sem mudar o arquivo | Mesmo `episodeId`; o episódio é regravado e o feed não duplica |
| 3 | Nota inválida | Subir um `curta.md` com uma frase | *Failed* em "a. Validar nota", sem novas tentativas, mensagem na DLQ e e-mail de alerta |
| 4 | Arquivo ignorado | Subir um `foto.png` | Nenhuma execução é criada |
| 5 | Falha de serviço | Trocar `voz_a` por um nome inexistente no `config.json` e fazer deploy | 3 novas tentativas em "c. Sintetizar audio", depois DLQ e e-mail. Desfaça a troca em seguida |

**Validar o feed:** antes de cadastrar nos apps, cole a `FeedUrl` num validador de RSS de podcast, como o Podbase ou o Cast Feed Validator. Ele aponta tags faltando, capa fora do tamanho e `enclosure` sem `length`.

**Conferência:** os cinco testes dão o resultado esperado e o validador não aponta erros (avisos sobre tags opcionais podem ser ignorados).

## Passo 23 · O fluxo do dia a dia

Toda mudança no projeto segue o mesmo ciclo:

```bash
# 1. edite os arquivos no VS Code
pytest                                   # 2. testes locais
cdk diff                                 # 3. o que vai mudar na AWS
git add .
git commit -m "Descreva a mudança"       # 4. salva a "foto" no seu computador
git push                                 # 5. envia para o GitHub
cdk deploy PodcastPipeline               # 6. atualiza a AWS (até o Passo 25)
```

Depois do Passo 25, o passo 6 deixa de existir: o `git push` dispara o deploy sozinho.

Boas práticas de commit: um commit por mudança lógica, com mensagens no imperativo ("Adiciona vinheta no início do episódio", "Corrige limite de caracteres"). Um histórico limpo também conta no portfólio.

## Passo 24 · Como funciona o deploy automático

O arquivo `.github/workflows/pipeline.yml` define duas etapas que o GitHub roda nos servidores dele:

1. **testes**, a cada push e pull request: instala as dependências, roda o `pytest` e gera o template com `cdk synth`. Se algo quebrar, o GitHub mostra um X vermelho e o deploy não acontece.
2. **deploy**, só na branch `main`, depois dos testes: entra na AWS e roda `cdk deploy`.

Para entrar na AWS, o GitHub **não usa chave de acesso**. Ele usa **OIDC**: a cada execução, o GitHub gera um token assinado que diz "sou o repositório `usuario/podcast-pipeline`, branch `main`". A AWS confere a assinatura e entrega credenciais temporárias de uma role criada só para isso. Não existe segredo de longa duração que possa vazar. Esse é o padrão recomendado pela AWS e pelo GitHub.

## Passo 25 · Ligar o deploy automático

**1. Criar a role do GitHub na AWS.** No `config.json`, preencha:

```json
"github_repo": "<seu-usuario-github>/podcast-pipeline"
```

E rode:

```bash
cdk deploy PodcastGithubDeploy
```

No final, copie a saída `RoleArn` (algo como `arn:aws:iam::123456789012:role/podcast-pipeline-github-deploy`).

**2. Guardar os dados no GitHub.** No repositório, abra **Settings → Secrets and variables → Actions**:

- Na aba **Secrets**, clique em **New repository secret** duas vezes:
    - `AWS_DEPLOY_ROLE_ARN` = o `RoleArn` do item anterior
    - `PODCAST_EMAIL` = o mesmo e-mail do `config.local.json`
- Na aba **Variables**, clique em **New repository variable**:
    - `DEPLOY_ATIVO` = `true`

Os secrets ficam criptografados no GitHub e não aparecem nos logs.

**3. Enviar a mudança:**

```bash
git add config.json
git commit -m "Liga o deploy automático pelo GitHub Actions"
git push
```

**Conferência:** na aba **Actions** do repositório, o workflow `pipeline` roda as duas etapas e as duas ficam verdes. A etapa *deploy* termina mostrando as mesmas saídas do Passo 21. A partir daqui, todo `git push` na `main` atualiza a AWS sozinho.

> **Se der erro "Provider already exists"**, a sua conta já tem o provedor OIDC do GitHub (criado por outro projeto). Apague-o em **IAM → Identity providers** se não estiver em uso, ou peça ajuda para adaptar o `github_deploy_stack.py` para reaproveitar o existente.

# Parte 6 · Publicar e mostrar

## Passo 26 · Publicar nos apps de podcast

Os apps só precisam da `FeedUrl`. Depois do cadastro, eles leem o feed periodicamente, e cada nota nova vira episódio sem nenhum passo manual.

1. **Apple Podcasts:** entre no Podcasts Connect com o seu Apple ID, adicione um programa novo informando a URL do feed e envie para revisão. A aprovação costuma levar de um a alguns dias.
2. **Spotify:** no Spotify for Creators, escolha adicionar um podcast existente e cole a URL do feed. O Spotify envia um código para o e-mail do feed para confirmar a posse.
3. **Outros apps** (Pocket Casts, Overcast e afins) costumam ler o diretório da Apple ou aceitar a URL direto.

A `FeedUrl` vira o endereço permanente do programa. Se pretende usar domínio próprio (Passo 19), configure antes deste passo.

## Passo 27 · Portfólio e LinkedIn

**No GitHub:**

- O `README.md` já traz o problema, o diagrama, as decisões de arquitetura e como rodar. Complete com um link para um episódio de exemplo e, se possível, um GIF ou vídeo curto.
- Fixe o repositório no seu perfil: em github.com/<usuario>, clique em **Customize your pins**.
- Adicione *topics* ao repositório (engrenagem ao lado de *About*): `aws`, `aws-cdk`, `serverless`, `bedrock`, `step-functions`, `generative-ai`, `python`.
- Mantenha a aba **Actions** verde: ela mostra que o projeto tem testes e deploy automático.

**No LinkedIn**, um post que funciona bem segue esta ordem:

1. **Gancho:** o resultado em uma frase ("Transformei minhas anotações em um podcast com duas vozes, sem nenhum servidor").
2. **Demonstração:** um vídeo de 30 a 60 segundos ou o áudio de um episódio.
3. **Como funciona:** a imagem da arquitetura e 3 ou 4 frases sobre o fluxo.
4. **O que aprendi:** os quatro ajustes ao diagrama são o melhor material, porque mostram que você entendeu as limitações dos serviços.
5. **Link** para o repositório.

Gravar a tela enquanto sobe uma nota e o episódio aparece no app de podcast costuma ser a demonstração mais forte.

**Nunca publique:** o conteúdo do `config.local.json`, chaves de acesso, prints com o número completo da conta ou com o seu e-mail pessoal.

## Custos e como desligar

O pipeline não cobra por hora parada. S3, DynamoDB, Lambda, Step Functions e EventBridge custam frações de centavo por episódio, e o CloudFront tem uma camada gratuita generosa. O custo real de cada episódio vem de duas fontes:

- **Bedrock:** cobrado por tokens. O console mostra o preço do modelo no catálogo (Claude Sonnet 5.5, em dezembro de 2026: US$ 2,20 por milhão de tokens de entrada e US$ 11 por milhão de saída). Um roteiro de 20 minutos fica na casa dos centavos de dólar.
- **Polly:** cobrado por caractere sintetizado. As vozes generativas custam mais que as neurais. Confira a página de preços do Polly.

Recomendações:

1. Crie um alerta de orçamento: no console, abra **Billing and Cost Management → Budgets → Create budget**, escolha o modelo *Monthly cost budget* e defina, por exemplo, US$ 5 com aviso por e-mail.
2. Para desligar tudo: `cdk destroy PodcastPipeline` (e `cdk destroy PodcastGithubDeploy`, se criou). Com `apagar_dados_no_destroy` em `false`, os buckets e a tabela ficam guardados. Apague-os à mão no console quando não precisar mais deles.

## Problemas comuns

| Sintoma | Causa provável | O que fazer |
|---|---|---|
| `aws login` dá erro de *authorization expired* no CloudShell | O CloudShell roda num servidor da AWS e não recebe a resposta do navegador | No CloudShell o login não é necessário. No seu computador, `aws login` funciona |
| `python` não é reconhecido (Windows) ou só `python3` funciona (Mac) | Nome do comando muda entre sistemas | Use `python3` no Mac fora do `.venv`. Dentro do `.venv` ativo, `python` funciona nos dois |
| `Activate.ps1 cannot be loaded` (Windows) | Política de execução do PowerShell | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| *Falta o seu e-mail* no `cdk synth` ou `cdk deploy` | `config.local.json` ausente ou com o e-mail de exemplo | Refaça o item 1 do Passo 9 |
| `cdk` diz que não encontrou credenciais, mas `aws sts get-caller-identity` funciona | Versão do CDK que ainda não lê o `aws login` | Atualize com `npm install -g aws-cdk`. Se persistir, veja o quadro abaixo |
| `AccessDeniedException` no passo "b. Gerar roteiro" | Formulário do Claude não enviado ou ID do modelo errado | Refaça o Passo 5 e confira o `model_id` |
| `ValidationException` sobre *on-demand throughput* | Foi usado o ID do modelo em vez do inference profile | Use o ID que começa com `us.` (Passo 5) |
| Deploy do GitHub falha em *Entrar na AWS* | Secret com o ARN errado, `github_repo` diferente do nome real ou deploy rodado fora da `main` | Confira os três; o `github_repo` diferencia maiúsculas de minúsculas |

**Se o CDK não ler as credenciais do `aws login`**, crie um perfil que as repassa. No arquivo `~/.aws/config` (Windows: `C:\Users\<voce>\.aws\config`), acrescente:

```ini
[profile podcast]
credential_process = aws configure export-credentials --profile default --format process
region = us-east-1
```

E acrescente `--profile podcast` aos comandos `cdk`, por exemplo `cdk deploy PodcastPipeline --profile podcast`.

## Checklist final

- [ ] Ferramentas instaladas e `aws sts get-caller-identity` mostrando o `luiz-aws-admin`
- [ ] Formulário do Claude enviado e `model_id` conferido no `config.json`
- [ ] `pytest` com 16 testes passando
- [ ] `config.local.json` com o seu e-mail, fora do GitHub
- [ ] Repositório no GitHub com o README e a aba Actions verde
- [ ] `cdk deploy` concluído, com `FeedUrl` anotada
- [ ] Assinatura de e-mail do SNS confirmada
- [ ] `capa.jpg` quadrada entre 1.400 e 3.000 px no `podcast-audio`
- [ ] Os cinco testes do Passo 22 passaram
- [ ] Feed sem erros no validador
- [ ] Deploy automático ligado (Passo 25)
- [ ] Bedrock restrito aos ARNs do modelo (Passo 20)
- [ ] Alerta de orçamento criado
- [ ] Programa enviado ao Apple Podcasts e ao Spotify
- [ ] Repositório fixado no perfil e post no LinkedIn publicado
