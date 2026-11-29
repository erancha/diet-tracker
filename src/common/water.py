"""The water a user records as they drink it, and the floor a day's recorded total sets under
the close's water answer.

One DynamoDB item per recorded amount, under the partition key of the user's sub and the sort
key "{day}#{id}", the shape the meals table uses. The id opens with the time elapsed in the day,
so a key-ordered query reads a day's entries oldest first.

- add / entries / delete: the entries of one day
- total_cc: what a day's entries sum to
- floor: the water answer nearest a total"""

import secrets

from boto3.dynamodb.conditions import Key

from common.dates import elapsed_in_day
from common.paging import query_all


def add(table, sub, day, cc, at) -> str:
    """Stores one recorded amount in `day`, drunk at the ISO moment `at`, and returns its id."""
    # The random suffix separates taps within one second, which the elapsed prefix collides on.
    entry_id = f"{elapsed_in_day(day, at)}-{secrets.token_hex(3)}"
    table.put_item(Item={"pk": sub, "sk": f"{day}#{entry_id}", "at": at, "cc": cc})
    return entry_id


def entries(table, sub, day) -> list:
    """The day's recorded amounts, oldest first."""
    items = query_all(
        table, KeyConditionExpression=Key("pk").eq(sub) & Key("sk").begins_with(f"{day}#"))
    return [{"id": item["sk"].split("#", 1)[1], "at": item["at"], "cc": int(item["cc"])}
            for item in items]


def delete(table, sub, day, entry_id) -> None:
    """Removes one recorded amount; raises KeyError when the day holds no such entry."""
    try:
        table.delete_item(Key={"pk": sub, "sk": f"{day}#{entry_id}"},
                          ConditionExpression="attribute_exists(pk)")
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        raise KeyError(entry_id)


def total_cc(entries) -> int:
    return sum(entry["cc"] for entry in entries)


def floor(question, cc) -> float:
    """The value of the water question's choice nearest a recorded total of `cc`, the higher
    choice when the total falls midway between two. A total short of every choice maps to the
    lowest one, which constrains nothing."""
    # Compared in whole cc: a midpoint such as 2250 is exact there and not in float litres.
    return min(question.choices,
               key=lambda choice: (abs(round(choice.value * 1000) - cc), -choice.value)).value
