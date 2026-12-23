"""Toda a infraestrutura do pipeline: nota no S3 -> roteiro (Bedrock) ->
áudio (Polly) -> episódio no feed RSS (CloudFront).

Os comentários "Passo N" apontam para a seção correspondente do docs/GUIA.md.
"""
from pathlib import Path

from aws_cdk import (
    CfnOutput, Duration, RemovalPolicy, Stack,
    aws_cloudfront as cloudfront,
    aws_cloudfront_origins as origins,
    aws_cloudwatch as cw,
    aws_cloudwatch_actions as cw_actions,
    aws_dynamodb as ddb,
    aws_events as events,
    aws_events_targets as targets,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_logs as logs,
    aws_s3 as s3,
    aws_sns as sns,
    aws_sns_subscriptions as subs,
    aws_sqs as sqs,
    aws_ssm as ssm,
    aws_stepfunctions as sfn,
    aws_stepfunctions_tasks as tasks,
)
from constructs import Construct

PASTA_LAMBDAS = Path(__file__).resolve().parent.parent / "lambdas"


class PodcastPipelineStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, config: dict, **kwargs):
        super().__init__(scope, construct_id, **kwargs)
        cfg = config

        # ------------------------------------------------------------------
        # Passo 11: armazenamento, 4 buckets privados e 1 tabela
        # ------------------------------------------------------------------
        apagar = cfg.get("apagar_dados_no_destroy", False)
        remocao = RemovalPolicy.DESTROY if apagar else RemovalPolicy.RETAIN
        privado = dict(
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=remocao,
            auto_delete_objects=apagar,
        )

        notes_input = s3.Bucket(self, "NotesInput", event_bridge_enabled=True, **privado)
        work = s3.Bucket(
            self, "Work",
            lifecycle_rules=[s3.LifecycleRule(expiration=Duration.days(30))],
            **privado,
        )
        audio = s3.Bucket(self, "PodcastAudio", **privado)
        feed = s3.Bucket(self, "Feed", **privado)

        episodes = ddb.Table(
            self, "Episodes",
            partition_key=ddb.Attribute(name="episodeId", type=ddb.AttributeType.STRING),
            billing_mode=ddb.BillingMode.PAY_PER_REQUEST,
            point_in_time_recovery_specification=ddb.PointInTimeRecoverySpecification(
                point_in_time_recovery_enabled=True),
            removal_policy=remocao,
        )

        # ------------------------------------------------------------------
        # Passos 12 a 15: as quatro Lambdas, todas no mesmo padrão
        # ------------------------------------------------------------------
        def funcao(nome, pasta, timeout_s, memoria=256, env=None):
            return _lambda.Function(
                self, nome,
                runtime=_lambda.Runtime.PYTHON_3_13,
                handler="app.handler",
                code=_lambda.Code.from_asset(str(PASTA_LAMBDAS / pasta)),
                timeout=Duration.seconds(timeout_s),
                memory_size=memoria,
                environment=env or {},
                tracing=_lambda.Tracing.ACTIVE,
                log_group=logs.LogGroup(
                    self, f"{nome}Logs",
                    retention=logs.RetentionDays.ONE_MONTH,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
            )

        # a. Validar nota
        validar = funcao("ValidarNota", "validar_nota", 30)
        notes_input.grant_read(validar)

        # b. Gerar roteiro (Bedrock)
        gerar = funcao("GerarRoteiro", "gerar_roteiro", 300, memoria=512, env={
            "MODEL_ID": cfg["model_id"],
            "MAX_TOKENS": str(cfg.get("max_tokens", 8000)),
            "WORK_BUCKET": work.bucket_name,
            "NOME_A": cfg["nome_a"],
            "NOME_B": cfg["nome_b"],
        })
        notes_input.grant_read(gerar)
        work.grant_write(gerar)
        chave = ssm.StringParameter.from_secure_string_parameter_attributes(
            self, "ChaveAnthropic", parameter_name=cfg["anthropic_param"])
        gerar.add_environment("ANTHROPIC_PARAM", cfg["anthropic_param"])
        chave.grant_read(gerar)

        # c. Sintetizar áudio (Polly)
        sintetizar = funcao("SintetizarAudio", "sintetizar_audio", 900, memoria=1024, env={
            "WORK_BUCKET": work.bucket_name,
            "AUDIO_BUCKET": audio.bucket_name,
            "VOZ_A": cfg["voz_a"],
            "VOZ_B": cfg["voz_b"],
            "ENGINE": cfg.get("engine", "generative"),
            "IDIOMA": cfg.get("idioma", "pt-BR"),
        })
        work.grant_read(sintetizar)
        audio.grant_write(sintetizar)
        sintetizar.add_to_role_policy(iam.PolicyStatement(
            actions=["polly:SynthesizeSpeech"], resources=["*"]))

        # d. Publicar episódio (CDN_URL e PODCAST_SITE entram depois do CloudFront)
        publicar = funcao("PublicarEpisodio", "publicar_episodio", 60, env={
            "TABELA": episodes.table_name,
            "FEED_BUCKET": feed.bucket_name,
            "PODCAST_TITULO": cfg["podcast_titulo"],
            "PODCAST_DESCRICAO": cfg["podcast_descricao"],
            "PODCAST_AUTOR": cfg["podcast_autor"],
            "PODCAST_EMAIL": cfg["email"],
            "PODCAST_CATEGORIA": cfg["podcast_categoria"],
        })
        episodes.grant_read_write_data(publicar)
        feed.grant_write(publicar)

        # ------------------------------------------------------------------
        # Passo 16: máquina de estados com novas tentativas e DLQ
        # ------------------------------------------------------------------
        dlq = sqs.Queue(
            self, "FilaDLQ",
            retention_period=Duration.days(14),
            encryption=sqs.QueueEncryption.SQS_MANAGED,
        )

        # Caminho de falha: grava o estado atual (entrada + erro) na DLQ e encerra
        tratar_falha = tasks.SqsSendMessage(
            self, "Enviar para a DLQ",
            queue=dlq,
            message_body=sfn.TaskInput.from_json_path_at("$"),
        ).next(sfn.Fail(self, "Falhou", cause="Episódio não gerado; detalhes na DLQ"))

        def passo(nome, fn):
            t = tasks.LambdaInvoke(self, nome, lambda_function=fn, payload_response_only=True)
            t.add_retry(errors=["NotaInvalida"], max_attempts=0)
            t.add_retry(errors=["AnthropicRecusou"], max_attempts=0)
            t.add_retry(errors=["RoteiroInvalido"], max_attempts=2, interval=Duration.seconds(5))
            t.add_retry(errors=["States.ALL"], max_attempts=3,
                        interval=Duration.seconds(10), backoff_rate=2)
            t.add_catch(tratar_falha, errors=["States.ALL"], result_path="$.erro")
            return t

        definicao = (
            passo("a. Validar nota", validar)
            .next(passo("b. Gerar roteiro", gerar))
            .next(passo("c. Sintetizar audio", sintetizar))
            .next(passo("d. Publicar episodio", publicar))
            .next(sfn.Succeed(self, "Publicado"))
        )

        maquina = sfn.StateMachine(
            self, "Pipeline",
            definition_body=sfn.DefinitionBody.from_chainable(definicao),
            timeout=Duration.minutes(30),
            tracing_enabled=True,
            logs=sfn.LogOptions(
                destination=logs.LogGroup(
                    self, "PipelineLogs",
                    retention=logs.RetentionDays.ONE_MONTH,
                    removal_policy=RemovalPolicy.DESTROY,
                ),
                level=sfn.LogLevel.ERROR,
                include_execution_data=True,
            ),
        )

        # ------------------------------------------------------------------
        # Passo 17: gatilho S3 -> EventBridge -> Step Functions
        # ------------------------------------------------------------------
        regra = events.Rule(
            self, "NovaNota",
            event_pattern=events.EventPattern(
                source=["aws.s3"],
                detail_type=["Object Created"],
                detail={
                    "bucket": {"name": [notes_input.bucket_name]},
                    "object": {"key": [{"suffix": ".md"}, {"suffix": ".txt"}]},
                },
            ),
        )
        regra.add_target(targets.SfnStateMachine(
            maquina,
            input=events.RuleTargetInput.from_object({
                "bucket": events.EventField.from_path("$.detail.bucket.name"),
                "key": events.EventField.from_path("$.detail.object.key"),
            }),
            retry_attempts=3,
            dead_letter_queue=dlq,  # evento que não conseguiu iniciar a máquina
        ))

        # ------------------------------------------------------------------
        # Passo 18: alarme da DLQ com e-mail via SNS
        # ------------------------------------------------------------------
        alertas = sns.Topic(self, "Alertas", display_name="Pipeline de podcast")
        alertas.add_subscription(subs.EmailSubscription(cfg["email"]))

        alarme_dlq = cw.Alarm(
            self, "MensagensNaDLQ",
            alarm_name="podcast-MensagensNaDLQ",
            alarm_description="Um episódio falhou; veja a mensagem na DLQ",
            metric=dlq.metric_approximate_number_of_messages_visible(
                period=Duration.minutes(1), statistic="Maximum"),
            threshold=0,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
            evaluation_periods=1,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )
        alarme_dlq.add_alarm_action(cw_actions.SnsAction(alertas))

        # ------------------------------------------------------------------
        # Passo 19: distribuição com CloudFront (Origin Access Control)
        # ------------------------------------------------------------------
        https = cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS
        cdn = cloudfront.Distribution(
            self, "CDN",
            comment="Audio e feed RSS do podcast",
            default_behavior=cloudfront.BehaviorOptions(
                origin=origins.S3BucketOrigin.with_origin_access_control(audio),
                viewer_protocol_policy=https,
                cache_policy=cloudfront.CachePolicy.CACHING_OPTIMIZED,
            ),
            additional_behaviors={
                "/feed.xml": cloudfront.BehaviorOptions(
                    origin=origins.S3BucketOrigin.with_origin_access_control(feed),
                    viewer_protocol_policy=https,
                    cache_policy=cloudfront.CachePolicy.CACHING_DISABLED,
                ),
            },
            price_class=cloudfront.PriceClass.PRICE_CLASS_ALL,
        )

        url_cdn = f"https://{cdn.distribution_domain_name}"
        publicar.add_environment("CDN_URL", url_cdn)
        publicar.add_environment("PODCAST_SITE", cfg.get("podcast_site") or url_cdn)

        # ------------------------------------------------------------------
        # Passo 20: alarme de execuções com falha, timeout ou abortadas
        # ------------------------------------------------------------------
        alarme_exec = cw.Alarm(
            self, "ExecucoesFalhas",
            alarm_name="podcast-ExecucoesFalhas",
            alarm_description="Execução do pipeline falhou, expirou ou foi abortada",
            metric=cw.MathExpression(
                expression="f + t + a",
                using_metrics={
                    "f": maquina.metric_failed(period=Duration.minutes(5)),
                    "t": maquina.metric_timed_out(period=Duration.minutes(5)),
                    "a": maquina.metric_aborted(period=Duration.minutes(5)),
                },
            ),
            threshold=0,
            comparison_operator=cw.ComparisonOperator.GREATER_THAN_THRESHOLD,
            evaluation_periods=1,
            treat_missing_data=cw.TreatMissingData.NOT_BREACHING,
        )
        alarme_exec.add_alarm_action(cw_actions.SnsAction(alertas))

        # ------------------------------------------------------------------
        # Saídas que o cdk deploy imprime no final
        # ------------------------------------------------------------------
        CfnOutput(self, "FeedUrl", value=f"{url_cdn}/feed.xml")
        CfnOutput(self, "CdnUrl", value=url_cdn)
        CfnOutput(self, "BucketDeNotas", value=notes_input.bucket_name)
        CfnOutput(self, "BucketDeAudio", value=audio.bucket_name)
        CfnOutput(self, "BucketDeTrabalho", value=work.bucket_name)
        CfnOutput(self, "MaquinaArn", value=maquina.state_machine_arn)
        CfnOutput(self, "FilaDLQUrl", value=dlq.queue_url)
