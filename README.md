# Notas para Podcast: pipeline de IA serverless na AWS

Uma nota em `.md` ou `.txt` enviada ao S3 vira, em poucos minutos, um episódio de podcast em MP3 com **dois apresentadores**. O episódio é publicado num feed RSS que o Spotify e o Apple Podcasts leem. Não há servidor ligado: tudo roda sob demanda e é criado por código com o **AWS CDK (Python)**.

<!-- Coloque aqui um link para um episódio de exemplo ou um vídeo curto de demonstração -->

## Arquitetura

```mermaid
flowchart LR
    U([Nota .md/.txt]) --> S3in[(S3 notes-input)]
    S3in -- Object Created --> EB{{EventBridge}}
    EB --> SF

    subgraph SF[Step Functions]
        direction LR
        A[a. Validar nota] --> B[b. Gerar roteiro<br/>API da Anthropic / Claude]
        B --> C[c. Sintetizar áudio<br/>Polly, 2 vozes]
        C --> D[d. Publicar episódio]
    end

    B <--> W[(S3 work<br/>roteiro JSON)]
    C --> AU[(S3 podcast-audio<br/>MP3)]
    D --> DB[(DynamoDB<br/>episodes)]
    D --> FE[(S3 feed<br/>feed.xml)]
    AU --> CF[CloudFront]
    FE --> CF
    CF --> APP([Apps de podcast])

    SF -. falha após novas tentativas .-> DLQ[(SQS DLQ)]
    DLQ -.-> AL[Alarme CloudWatch] -.-> SNS[SNS e-mail]
```

## Decisões de arquitetura

O desenho inicial tinha quatro pontos que não funcionariam na AWS. Este projeto corrige cada um:

| Ideia inicial | Problema | Solução adotada |
|---|---|---|
| Notificação do S3 chama o Step Functions | Notificações nativas do S3 só chegam a Lambda, SQS ou SNS | S3 → **EventBridge** → Step Functions |
| Polly gera o diálogo de duas vozes | Cada chamada ao Polly usa uma única voz | Uma chamada por fala, com a voz do apresentador, e os MP3s concatenados |
| `StartSpeechSynthesisTask` devolve o áudio | A tarefa é assíncrona e grava no S3 depois | `SynthesizeSpeech` síncrono, trecho a trecho, dentro da Lambda |
| A DLQ envia o alerta ao SNS | O SQS não publica no SNS sozinho | **Alarme do CloudWatch** sobre a fila, com ação no SNS |

Outras escolhas:
- **O roteiro em JSON estruturado** (cada fala marcada com A ou B) torna a síntese de voz direta e testável.
- **Um bucket intermediário (`work`)** guarda o roteiro, porque o Step Functions limita cada mensagem a 256 KB.
- **O `episodeId` é derivado do nome e do ETag da nota**: reenviar a mesma nota regrava o episódio em vez de duplicá-lo.
- **Novas tentativas diferentes para cada tipo de erro**: nota inválida não é repetida, roteiro malformado é repetido 2 vezes e falhas passageiras 3 vezes, com espera crescente.
- **Privilégio mínimo**: cada Lambda tem a própria role, só com o que precisa. O deploy pelo GitHub Actions usa **OIDC**, sem chave de acesso guardada.

## Tecnologias

AWS CDK (Python) · Step Functions · Lambda (Python 3.13) · API da Anthropic (Claude) · Amazon Polly (vozes generativas) · S3 · DynamoDB · EventBridge · SQS · SNS · CloudWatch · X-Ray · CloudFront (OAC) · GitHub Actions (OIDC)

## Estrutura

```
├── app.py                       # ponto de entrada do CDK
├── config.json                  # região, modelo, vozes, dados do programa
├── config.local.example.json    # modelo do arquivo com seu e-mail (não versionado)
├── podcast_pipeline/
│   ├── podcast_pipeline_stack.py   # toda a infraestrutura
│   ├── github_deploy_stack.py      # role OIDC para o GitHub Actions
│   └── config.py
├── lambdas/
│   ├── validar_nota/app.py
│   ├── gerar_roteiro/app.py
│   ├── sintetizar_audio/app.py
│   └── publicar_episodio/app.py
├── tests/                       # testes das Lambdas, sem AWS
├── exemplos/nota-exemplo.md
├── docs/GUIA.md                 # guia completo, passo a passo
└── .github/workflows/pipeline.yml  # testes + deploy automático
```

## Como rodar

Pré-requisitos: conta AWS, Python 3.12+, Node.js 20+, AWS CLI 2.32+ e AWS CDK. O guia completo, do zero, está em [`docs/GUIA.md`](docs/GUIA.md).

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
cp config.local.example.json config.local.json      # e coloque seu e-mail
pytest                                               # testes locais
aws login                                            # credenciais temporárias
cdk bootstrap                                        # uma vez por conta/região
cdk deploy PodcastPipeline
aws s3 cp exemplos/nota-exemplo.md s3://<BucketDeNotas>/
```

## Custos

O pipeline não cobra por hora: S3, DynamoDB, Lambda e Step Functions custam frações de centavo por episódio. A maior parte do custo vem do Claude (tokens do roteiro) e do Polly (caracteres sintetizados). Confira os preços atuais da sua região antes de gerar muitos episódios.

Para remover tudo: `cdk destroy PodcastPipeline`. Os buckets e a tabela ficam guardados por segurança, a menos que `apagar_dados_no_destroy` seja `true` no `config.json`.
