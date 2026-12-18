from app.api.config import WebConfig
from app.api.factory import create_app


def test_read_only_schema():
    schema = create_app(config=WebConfig(_env_file=None)).openapi()
    base = "/api/v1/notifications"
    for suffix, operation in (("", "listNotifications"), ("/{delivery_id}", "getNotification")):
        path = schema["paths"][base + suffix]
        assert set(path) == {"get"}
        assert path["get"]["operationId"] == operation
        assert {"401", "403", "422", "503"} <= path["get"]["responses"].keys()
    limit = next(p for p in schema["paths"][base]["get"]["parameters"] if p["name"] == "limit")[
        "schema"
    ]
    assert [limit[k] for k in ("minimum", "maximum", "default")] == [1, 200, 50]
    view = schema["components"]["schemas"]["NotificationDeliveryView"]
    assert set(view["properties"]) == {
        "delivery_id",
        "notification_id",
        "kind",
        "channel",
        "recipient",
        "status",
        "error_code",
        "attempts",
        "digest_date",
        "created_at",
        "updated_at",
    }
