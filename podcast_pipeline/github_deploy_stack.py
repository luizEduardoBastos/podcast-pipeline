"""Role IAM que o GitHub Actions assume para fazer deploy, sem chave de acesso.

O GitHub prova quem é com um token OIDC; a AWS só aceita tokens do seu
repositório, na branch main. A role não tem permissão de administrador:
ela só pode assumir as roles que o `cdk bootstrap` criou (cdk-*).
"""
from aws_cdk import CfnOutput, Duration, Stack
from aws_cdk import aws_iam as iam
from constructs import Construct

GITHUB_OIDC = "token.actions.githubusercontent.com"


class GithubDeployStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, *, repo: str, **kwargs):
        super().__init__(scope, construct_id, **kwargs)

        provedor = iam.OpenIdConnectProvider(
            self, "GithubOidc",
            url=f"https://{GITHUB_OIDC}",
            client_ids=["sts.amazonaws.com"],
        )

        role = iam.Role(
            self, "GithubDeployRole",
            role_name="podcast-pipeline-github-deploy",
            description=f"Deploy do podcast-pipeline pelo GitHub Actions ({repo})",
            max_session_duration=Duration.hours(1),
            assumed_by=iam.WebIdentityPrincipal(
                provedor.open_id_connect_provider_arn,
                conditions={
                    "StringEquals": {f"{GITHUB_OIDC}:aud": "sts.amazonaws.com"},
                    "StringLike": {f"{GITHUB_OIDC}:sub": f"repo:{repo}:ref:refs/heads/main"},
                },
            ),
        )
        role.add_to_policy(iam.PolicyStatement(
            actions=["sts:AssumeRole"],
            resources=[f"arn:aws:iam::{self.account}:role/cdk-*"],
        ))

        CfnOutput(self, "RoleArn", value=role.role_arn,
                  description="Cole no GitHub como o secret AWS_DEPLOY_ROLE_ARN")
