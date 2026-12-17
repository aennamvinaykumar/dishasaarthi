#!/usr/bin/env python3
"""AWS CDK entry point for DishaSaarthi."""

import aws_cdk as cdk

from infra.dishasaarthi_stack import DishaSaarthiStack

app = cdk.App()
DishaSaarthiStack(app, "DishaSaarthiStack")
app.synth()
