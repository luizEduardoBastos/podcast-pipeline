#!/usr/bin/env python3
"""Ponto de entrada do CDK: monta as stacks a partir do config.json."""
import os

import aws_cdk as cdk

from podcast_pipeline.config import carregar_config
from podcast_pipeline.github_deploy_stack import GithubDeployStack
from podcast_pipeline.podcast_pipeline_stack import PodcastPipelineStack

cfg = carregar_config()
app = cdk.App()

# A conta vem das credenciais em uso (aws login ou GitHub Actions),
# então o ID da conta não precisa ficar escrito no repositório.
env = cdk.Environment(account=os.environ.get("CDK_DEFAULT_ACCOUNT"), region=cfg["regiao"])

PodcastPipelineStack(app, "PodcastPipeline", config=cfg, env=env)

# Stack opcional: role que o GitHub Actions usa para fazer deploy (Passo 25)
if cfg.get("github_repo"):
    GithubDeployStack(app, "PodcastGithubDeploy", repo=cfg["github_repo"], env=env)

app.synth()
