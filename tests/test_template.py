"""Consistency checks on the deployment template that only a deploy would otherwise reveal."""

from pathlib import Path

import yaml

TEMPLATE = Path(__file__).parent.parent / "scripts" / "template.yaml"
STACK_PARAMS = Path(__file__).parent.parent / "scripts" / "lib" / "stack-params.sh"


class _CloudFormationLoader(yaml.SafeLoader):
    """Reads a SAM template as plain data: CloudFormation's shorthand tags (!Ref, !Sub, !GetAtt)
    carry no meaning for these checks, so every tag collapses to its scalar or collection."""


_CloudFormationLoader.add_multi_constructor(
    "!", lambda loader, suffix, node: node.value if isinstance(node, yaml.ScalarNode)
    else loader.construct_sequence(node) if isinstance(node, yaml.SequenceNode)
    else loader.construct_mapping(node))


def _api_function():
    template = yaml.load(TEMPLATE.read_text(), Loader=_CloudFormationLoader)
    return template["Resources"]["ApiFunction"], template["Resources"]["Api"]


def test_every_routed_method_is_allowed_by_the_apis_cors_rules():
    api_function, api = _api_function()
    routed = {event["Properties"]["Method"]
              for event in api_function["Properties"]["Events"].values()
              if event["Type"] == "HttpApi"}
    allowed = set(api["Properties"]["CorsConfiguration"]["AllowMethods"])
    assert routed - allowed == set()


def _load_template():
    return yaml.load(TEMPLATE.read_text(), Loader=_CloudFormationLoader)


def test_admin_listing_is_routed_gated_and_granted_pool_access():
    # The admin activity route needs the route itself, the address the caller is recognized by,
    # and the rights to enumerate the pool, count chats and look up address verification — a
    # missing one surfaces only when the admin opens the listing on a deployed stack.
    template = _load_template()
    api_function = template["Resources"]["ApiFunction"]["Properties"]
    routes = {(e["Properties"]["Method"], e["Properties"]["Path"])
              for e in api_function["Events"].values() if e["Type"] == "HttpApi"}
    assert ("GET", "/admin/activity") in routes
    assert api_function["Environment"]["Variables"]["ADMIN_EMAIL"] == "AdminEmail"
    assert "ListUsersPolicy" in api_function["Policies"]
    assert {"DynamoDBReadPolicy": {"TableName": "ChatHistoryTable"}} in api_function["Policies"]
    assert any(statement["Action"] == "ses:GetIdentityVerificationAttributes"
               for policy in api_function["Policies"] if isinstance(policy, dict)
               for statement in policy.get("Statement", []))
    assert "ListUsersPolicy" in template["Resources"]["NudgeFunction"]["Properties"]["Policies"]
    assert "AdminEmail=" in STACK_PARAMS.read_text()


def test_chat_function_can_address_the_admin_quota_notice():
    # The quota notice needs the admin's address and the SES grant on the same function; a
    # missing one surfaces only when a deployed user first crosses the limit.
    chat_function = _load_template()["Resources"]["ChatFunction"]["Properties"]
    assert chat_function["Environment"]["Variables"]["ADMIN_EMAIL"] == "AdminEmail"
    assert "NotifyPolicy" in chat_function["Policies"]


def test_chat_function_reads_every_table_the_context_block_queries():
    # The chat context block attaches the asker's days, meals and weights; a table missing from
    # the read grants surfaces only as a 500 on a deployed stack's first chat question.
    policies = _load_template()["Resources"]["ChatFunction"]["Properties"]["Policies"]
    for table in ("DaysTable", "MealsTable", "WeightsTable"):
        assert {"DynamoDBReadPolicy": {"TableName": table}} in policies


def test_public_chats_are_indexed_by_visibility_and_the_chat_function_can_name_their_askers():
    # An index, route or grant missing here surfaces only when the first public chat is opened
    # on a deployed stack. The index name is read from code, so the query cannot drift from it.
    from common import chat_history
    template = _load_template()
    (index,) = template["Resources"]["ChatHistoryTable"]["Properties"]["GlobalSecondaryIndexes"]
    assert index["IndexName"] == chat_history.VISIBILITY_INDEX
    assert [(key["AttributeName"], key["KeyType"]) for key in index["KeySchema"]] == [
        ("visibility", "HASH"), ("sk", "RANGE")]
    chat_function = template["Resources"]["ChatFunction"]["Properties"]
    routes = {(e["Properties"]["Method"], e["Properties"]["Path"])
              for e in chat_function["Events"].values() if e["Type"] == "HttpApi"}
    assert {("PUT", "/chat/{at}/visibility"), ("DELETE", "/chat/{at}/visibility"),
            ("GET", "/chat/public"), ("GET", "/chat/count")} <= routes
    assert "ListUsersPolicy" in chat_function["Policies"]


def test_the_app_question_consumer_is_granted_every_table_and_service_a_job_touches():
    # A recap reads the user's days, meals and weights, replaces its own chat in the transcript
    # with the answered follow-up (a delete and a put in one transaction), and keeps a refused
    # email for the app; a debrief reads and stores the same way. A missing grant surfaces only
    # as a dead-lettered user on a deployed stack, after the scheduler has long returned.
    policies = _load_template()["Resources"]["AppQuestionFunction"]["Properties"]["Policies"]
    for table in ("DaysTable", "MealsTable", "WeightsTable"):
        assert {"DynamoDBReadPolicy": {"TableName": table}} in policies
    assert {"DynamoDBCrudPolicy": {"TableName": "ChatHistoryTable"}} in policies
    assert {"DynamoDBWritePolicy": {"TableName": "UndeliveredTable"}} in policies
    assert "NotifyPolicy" in policies
    assert "ListUsersPolicy" not in policies


def test_the_app_questions_are_fanned_out_one_user_per_invocation():
    # The weekly and morning jobs queue one message per user and a consumer answers each in its
    # own invocation. The pieces that keep that true — one message per invocation, a crash going
    # straight to the dead-letter queue, the consumer's wait fitting inside the queue's
    # visibility window, the scheduler's right to queue — fail only on a deployed stack.
    from handlers import nudge

    template = _load_template()
    resources = template["Resources"]
    consumer = resources["AppQuestionFunction"]["Properties"]
    assert getattr(nudge, consumer["Handler"].split(".")[-1])
    (event,) = consumer["Events"].values()
    assert event["Type"] == "SQS"
    assert event["Properties"]["Queue"] == "AppQuestionQueue.Arn"
    assert event["Properties"]["BatchSize"] == 1
    assert event["Properties"]["ScalingConfig"]["MaximumConcurrency"] == 2
    queue = resources["AppQuestionQueue"]["Properties"]
    assert queue["RedrivePolicy"] == {"deadLetterTargetArn": "AppQuestionDeadLetterQueue.Arn",
                                      "maxReceiveCount": 1}
    assert queue["VisibilityTimeout"] >= 6 * consumer["Timeout"]
    assert consumer["Timeout"] > nudge.APP_QUESTION_TIMEOUT_SECONDS
    nudge_policies = resources["NudgeFunction"]["Properties"]["Policies"]
    assert {"SQSSendMessagePolicy": {"QueueName": "AppQuestionQueue.QueueName"}} in nudge_policies
    shared_variables = template["Globals"]["Function"]["Environment"]["Variables"]
    assert shared_variables["APP_QUESTION_QUEUE_URL"] == "AppQuestionQueue"


def test_schedule_defaults_agree_with_the_app_config():
    # deploy.sh passes config/app.json's treat day and morning hour as parameter overrides, so the
    # template's own defaults never reach a deployed stack. Left to drift they would still mislead
    # anyone reading the template for when a job fires.
    from common import appconfig

    from conftest import APP_CONFIG
    parameters = _load_template()["Parameters"]
    config = appconfig.load(APP_CONFIG)
    assert parameters["TreatDayWeekday"]["Default"] == config.treat_day.weekday
    assert parameters["MorningHour"]["Default"] == config.morning_notifications.hour
    hour, minute = config.day_close.close_until.split(":")
    assert parameters["CloseUntilCron"]["Default"] == f"{int(minute)} {int(hour)}"


def test_the_weekday_deploy_passes_the_schedules_is_the_treat_day():
    # config/app.json declares the treat day's weekday once, under treat_day. A deploy lifting the
    # weekday from anywhere else would schedule the recap on a day the app no longer names.
    weekday_override = next(line for line in STACK_PARAMS.read_text().splitlines()
                            if "TreatDayWeekday=" in line)
    assert "['treat_day']['weekday']" in weekday_override


def test_weekly_recap_fires_on_the_treat_day():
    # The recap is timed to read the weigh-in morning's weight, and the weigh-in falls on the
    # treat day. Spelling the weekday out here instead of reusing the parameter would let a
    # retargeted treat day leave the recap behind on the old night, reading a week-old weight.
    schedule = _load_template()["Resources"]["WeeklySchedule"]
    assert "${TreatDayWeekday}" in schedule["Properties"]["ScheduleExpression"]


def test_the_morning_notifications_fire_daily_at_the_configured_hour():
    # The weigh-in reminder is weekly but the debrief of a heavy yesterday can fall on any day, so
    # the one morning job runs every day and reads the weekday itself. The hour comes from the
    # parameter deploy.sh lifts out of config/app.json.
    schedule = _load_template()["Resources"]["MorningSchedule"]["Properties"]
    assert schedule["ScheduleExpression"] == "cron(0 ${MorningHour} * * ? *)"
    assert schedule["ScheduleExpressionTimezone"] == "Asia/Jerusalem"


def test_the_last_call_fires_once_a_night_at_half_past_nine():
    # One reminder a night: a second schedule naming the job would nudge an open day again.
    import json

    last_calls = [resource["Properties"]
                  for resource in _load_template()["Resources"].values()
                  if resource["Type"] == "AWS::Scheduler::Schedule"
                  and json.loads(resource["Properties"]["Target"]["Input"])["job"] == "last_call"]
    assert [(schedule["ScheduleExpression"], schedule["ScheduleExpressionTimezone"])
            for schedule in last_calls] == [("cron(30 21 * * ? *)", "Asia/Jerusalem")]


def test_every_scheduled_job_name_is_one_the_nudge_handler_dispatches():
    # A schedule invoking a job the handler has no entry for fails only when it fires, hours or
    # days after the deploy that introduced it.
    import json

    from handlers import nudge

    template = _load_template()
    scheduled = {json.loads(resource["Properties"]["Target"]["Input"])["job"]
                 for resource in template["Resources"].values()
                 if resource["Type"] == "AWS::Scheduler::Schedule"}
    assert scheduled == {"last_call", "weekly", "morning_notifications", "auto_close"}


def test_every_parameter_a_schedule_reads_is_passed_on_deploy():
    # CloudFormation keeps a stack's previous parameter value for every parameter a deploy does
    # not pass, so a changed template default never reaches a stack that already exists. A cron
    # built from a parameter must therefore have it passed on every deploy, or a retired hour goes
    # on firing against code that no longer expects it.
    import re

    template = _load_template()
    read_by_a_cron = {name
                      for resource in template["Resources"].values()
                      if resource["Type"] == "AWS::Scheduler::Schedule"
                      for name in re.findall(r"\$\{(\w+)\}",
                                             resource["Properties"]["ScheduleExpression"])}
    passed = STACK_PARAMS.read_text()
    assert [name for name in sorted(read_by_a_cron) if f"{name}=" not in passed] == []


def test_the_chat_function_outlives_the_gateway_so_a_slow_answer_is_still_stored():
    # The browser's request dies at the gateway's cap, but the invocation keeps waiting on the
    # answering service and stores what it says; the app then reads it from the transcript.
    from handlers import chat

    chat_function = _load_template()["Resources"]["ChatFunction"]["Properties"]
    assert chat_function["Timeout"] > chat.GATEWAY_WAIT_SECONDS


def test_the_next_meal_recommendation_is_routed_to_the_chat_function():
    template = _load_template()
    chat_function = template["Resources"]["ChatFunction"]["Properties"]
    routes = {(e["Properties"]["Method"], e["Properties"]["Path"])
              for e in chat_function["Events"].values() if e["Type"] == "HttpApi"}
    assert ("POST", "/chat/recommendation") in routes


def test_the_api_function_routes_and_stores_recorded_water():
    # The water routes need the route, the table's name in the environment and the right to
    # write it; a missing one surfaces only on the first tap against a deployed stack.
    template = _load_template()
    api_function = template["Resources"]["ApiFunction"]["Properties"]
    routes = {(e["Properties"]["Method"], e["Properties"]["Path"])
              for e in api_function["Events"].values() if e["Type"] == "HttpApi"}
    assert {("POST", "/water"), ("DELETE", "/water/{date}/{id}")} <= routes
    assert {"DynamoDBCrudPolicy": {"TableName": "WaterTable"}} in api_function["Policies"]
    assert template["Globals"]["Function"]["Environment"]["Variables"]["WATER_TABLE"] == "WaterTable"
    water_table = template["Resources"]["WaterTable"]["Properties"]
    assert water_table["KeySchema"] == template["Resources"]["MealsTable"]["Properties"]["KeySchema"]


def test_the_automatic_close_fires_daily_at_the_close_bound_and_can_read_the_water():
    # The job stores a day from its meals and recorded water at day_close.close_until; the
    # minute and hour come from the parameter deploy.sh lifts out of config/app.json.
    template = _load_template()
    schedule = template["Resources"]["AutoCloseSchedule"]["Properties"]
    assert schedule["ScheduleExpression"] == "cron(${CloseUntilCron} * * ? *)"
    assert schedule["ScheduleExpressionTimezone"] == "Asia/Jerusalem"
    assert schedule["Target"]["Input"] == '{"job": "auto_close"}'
    policies = template["Resources"]["NudgeFunction"]["Properties"]["Policies"]
    assert {"DynamoDBReadPolicy": {"TableName": "WaterTable"}} in policies
    assert {"DynamoDBCrudPolicy": {"TableName": "DaysTable"}} in policies
