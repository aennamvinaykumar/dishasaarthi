"""AWS CDK stack for DishaSaarthi (DynamoDB, SNS, Lambda, API Gateway, EventBridge)."""

from __future__ import annotations

from pathlib import Path
from aws_cdk import (
    CfnOutput,
    Duration,
    RemovalPolicy,
    Stack,
    aws_apigatewayv2 as apigwv2,
    aws_apigatewayv2_integrations as integrations,
    aws_dynamodb as dynamodb,
    aws_events as events,
    aws_events_targets as targets,
    aws_lambda as _lambda,
    aws_sns as sns,
)
from constructs import Construct


class DishaSaarthiStack(Stack):
    def __init__(self, scope: Construct, construct_id: str, **kwargs) -> None:
        super().__init__(scope, construct_id, **kwargs)

        trips_table = dynamodb.Table(
            self,
            "DishaSaarthiTrips",
            partition_key=dynamodb.Attribute(name="trip_id", type=dynamodb.AttributeType.STRING),
            sort_key=dynamodb.Attribute(name="timestamp", type=dynamodb.AttributeType.STRING),
            billing_mode=dynamodb.BillingMode.PAY_PER_REQUEST,
            removal_policy=RemovalPolicy.DESTROY,
        )

        alert_topic = sns.Topic(
            self,
            "DishaSaarthiAlerts",
            display_name="DishaSaarthi Winter Delay Alerts",
        )

        project_root = str(Path(__file__).resolve().parent.parent)
        analyzer_fn = _lambda.Function(
            self,
            "CascadeAnalyzerFunction",
            runtime=_lambda.Runtime.PYTHON_3_12,
            handler="src.handlers.lambda_handler.handler",
            code=_lambda.Code.from_asset(
                project_root,
                exclude=["cdk.out", ".git", "tests", "frontend", "__pycache__"],
            ),
            timeout=Duration.seconds(15),
            environment={
                "TRIPS_TABLE": trips_table.table_name,
                "ALERT_TOPIC_ARN": alert_topic.topic_arn,
            },
        )

        trips_table.grant_read_write_data(analyzer_fn)
        alert_topic.grant_publish(analyzer_fn)

        http_api = apigwv2.HttpApi(
            self,
            "DishaSaarthiApi",
            cors_preflight=apigwv2.CorsPreflightOptions(
                allow_origins=["*"],
                allow_methods=[apigwv2.CorsHttpMethod.GET, apigwv2.CorsHttpMethod.POST],
                allow_headers=["*"],
            ),
        )

        integration = integrations.HttpLambdaIntegration("AnalyzerIntegration", analyzer_fn)
        http_api.add_routes(
            path="/api/analyze",
            methods=[apigwv2.HttpMethod.GET],
            integration=integration,
        )
        http_api.add_routes(
            path="/api/alert",
            methods=[apigwv2.HttpMethod.POST],
            integration=integration,
        )

        # Proactive EventBridge schedule to re-check active winter trips
        events.Rule(
            self,
            "FogCheckSchedule",
            schedule=events.Schedule.rate(Duration.hours(2)),
            targets=[targets.LambdaFunction(analyzer_fn)],
        )

        CfnOutput(self, "ApiUrl", value=http_api.api_endpoint)
        CfnOutput(self, "DynamoTableName", value=trips_table.table_name)
        CfnOutput(self, "SnsTopicArn", value=alert_topic.topic_arn)

