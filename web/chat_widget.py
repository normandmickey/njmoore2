import json
import re
from datetime import date, time
from urllib import error, request as urllib_request

from django.apps import apps
from django.conf import settings
from django.db import models
from django.db.models import Q

try:
    from .report_assistant import build_report_query, execute_report_sql
except Exception:
    build_report_query = None
    execute_report_sql = None

try:
    from .notifications import sync_rule_schedule
except Exception:
    sync_rule_schedule = None

SEARCH_STOPWORDS = {
    "a", "an", "and", "are", "be", "for", "from", "how", "i", "in", "is", "it",
    "me", "of", "on", "or", "our", "show", "that", "the", "to", "what", "where",
    "which", "who", "with", "you",
}

EXCLUDED_MODEL_NAMES = {
    "formfieldmapping", "formtemplate", "notificationrun",
    "pdffieldmapping", "pdftemplate", "resourcefield",
}

EXCLUDED_MODEL_SUFFIXES = ("attachment", "mapping", "template", "run")


class ChatWidgetError(RuntimeError):
    pass


def widget_enabled() -> bool:
    return bool(
        getattr(settings, "CHAT_WIDGET_ENABLED", False)
        and str(getattr(settings, "CHAT_WIDGET_GATEWAY_URL", "")).strip()
        and str(getattr(settings, "CHAT_WIDGET_GATEWAY_TOKEN", "")).strip()
    )


def widget_gateway_url() -> str:
    return str(getattr(settings, "CHAT_WIDGET_GATEWAY_URL", "")).strip()


def widget_gateway_token() -> str:
    return str(getattr(settings, "CHAT_WIDGET_GATEWAY_TOKEN", "")).strip()


def widget_title() -> str:
    return str(getattr(settings, "CHAT_WIDGET_TITLE", "AI Copilot")).strip() or "AI Copilot"


def widget_welcome_message() -> str:
    return str(getattr(settings, "CHAT_WIDGET_WELCOME_MESSAGE", "Hi — ask me anything.")).strip() or "Hi — ask me anything."


def widget_button_label() -> str:
    return str(getattr(settings, "CHAT_WIDGET_BUTTON_LABEL", "AI Copilot")).strip() or "AI Copilot"


def normalize_history(history):
    normalized = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or "").strip().lower()
        content = str(item.get("content") or "").strip()
        if role not in {"user", "assistant"} or not content:
            continue
        normalized.append({"role": role, "content": content[:4000]})
    return normalized[-12:]


def _post_json(url, payload, headers):
    body = json.dumps(payload).encode("utf-8")
    req = urllib_request.Request(
        url,
        data=body,
        headers={**headers, "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib_request.urlopen(req, timeout=60) as response:
            raw = response.read().decode("utf-8")
            return response.status, raw, json.loads(raw or "{}")
    except error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return exc.code, raw, None
    except error.URLError as exc:
        raise ChatWidgetError(f"Provider request failed: {exc.reason}") from exc


def _candidate_models():
    try:
        app_config = apps.get_app_config("web")
    except LookupError:
        return []
    candidates = []
    for model in app_config.get_models():
        opts = model._meta
        model_name = opts.model_name.lower()
        if opts.abstract or opts.proxy:
            continue
        if model_name in EXCLUDED_MODEL_NAMES or model_name.endswith(EXCLUDED_MODEL_SUFFIXES):
            continue
        candidates.append(model)
    return candidates


def _search_terms(question):
    tokens = re.findall(r"[a-z0-9_@.-]+", str(question or "").lower())
    deduped = []
    for token in tokens:
        if len(token) < 2 or token in SEARCH_STOPWORDS or token.isdigit():
            continue
        if token not in deduped:
            deduped.append(token)
    return deduped[:6]


def _searchable_field_names(model):
    field_names = []
    for field in model._meta.get_fields():
        if not getattr(field, "concrete", False) or getattr(field, "many_to_many", False):
            continue
        if isinstance(field, (models.CharField, models.TextField, models.EmailField, models.SlugField)):
            field_names.append(field.name)
    return field_names[:6]


def _field_descriptions(model):
    rows = []
    for field in model._meta.get_fields():
        if not getattr(field, "concrete", False) or getattr(field, "many_to_many", False):
            continue
        if getattr(field, "auto_created", False):
            continue
        rows.append({
            "name": field.name,
            "type": field.get_internal_type(),
            "required": not getattr(field, "blank", False) and not getattr(field, "null", False),
        })
    return rows[:12]


def _serialize_value(value):
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def _serialize_instance(instance):
    data = {"id": instance.pk}
    for field in instance._meta.get_fields():
        if not getattr(field, "concrete", False) or getattr(field, "many_to_many", False):
            continue
        if getattr(field, "auto_created", False):
            continue
        if isinstance(field, (models.AutoField, models.BigAutoField, models.BinaryField, models.FileField)):
            continue
        value = getattr(instance, field.name, None)
        if value in (None, ""):
            continue
        serialized = _serialize_value(value)
        if isinstance(serialized, str) and len(serialized) > 200:
            serialized = serialized[:197] + "..."
        data[field.name] = serialized
        if len(data) >= 7:
            break
    return data


def _question_targets_model(question, model):
    haystack = str(question or "").lower()
    keywords = {
        model._meta.model_name,
        model._meta.verbose_name.lower(),
        model._meta.verbose_name_plural.lower(),
    }
    return any(keyword and keyword in haystack for keyword in keywords)


def _matches_for_model(model, question, terms):
    queryset = model.objects.all()
    searchable_fields = _searchable_field_names(model)
    targeted = _question_targets_model(question, model)
    if terms and searchable_fields:
        query = Q()
        for term in terms:
            term_query = Q()
            for field_name in searchable_fields:
                term_query |= Q(**{f"{field_name}__icontains": term})
            query |= term_query
        queryset = queryset.filter(query).distinct()
    elif targeted:
        queryset = queryset.order_by(f"-{model._meta.pk.name}")
    else:
        return []
    return [_serialize_instance(item) for item in queryset[:12]]


def build_app_context(question):
    terms = _search_terms(question)
    context = {
        "question_terms": terms,
        "models": [],
        "api_endpoints": [
            {"name": "reports_summary", "method": "GET", "path": "/api/reports/summary/", "purpose": "Read high-level app summary metrics."},
            {"name": "inventory_push", "method": "POST", "path": "/api/inventory/push/", "purpose": "Create inventory records via API."},
            {"name": "jobs_push", "method": "POST", "path": "/api/jobs/push/", "purpose": "Create job records via API."},
            {"name": "tasks_push", "method": "POST", "path": "/api/tasks/push/", "purpose": "Create task records via API."},
            {"name": "clients_push", "method": "POST", "path": "/api/clients/push/", "purpose": "Create client records via API."},
            {"name": "notifications", "method": "GET/POST", "path": "/notifications/", "purpose": "Manage notification rules."},
        ],
    }
    for model in _candidate_models():
        model_context = {
            "name": model._meta.verbose_name_plural.title(),
            "model": model._meta.model_name,
            "total": model.objects.count(),
            "fields": _field_descriptions(model),
        }
        matches = _matches_for_model(model, question, terms)
        if matches:
            model_context["matches"] = matches
        context["models"].append(model_context)
    return context


def available_actions():
    actions = [
        {
            "tool": "query_data",
            "description": "Run a safe read-only data query against the app using natural language.",
            "requires_confirmation": False,
            "args": {
                "prompt": "Natural-language query request, like 'show open tasks due this week'.",
            },
        },
    ]
    try:
        apps.get_model("web", "Task")
        actions.append({
            "tool": "create_task",
            "description": "Create a task record in the app.",
            "requires_confirmation": True,
            "args": {
                "title": "Required task title.",
                "job": "Optional related job name.",
                "assignee": "Optional assignee.",
                "due_date": "Optional due date in YYYY-MM-DD format.",
                "notes": "Optional task notes.",
            },
        })
    except LookupError:
        pass
    try:
        apps.get_model("web", "Client")
        actions.append({
            "tool": "create_client",
            "description": "Create a client/contact record in the app.",
            "requires_confirmation": True,
            "args": {
                "name": "Required client or company name.",
                "primary_contact": "Optional main contact name.",
                "email": "Optional email address.",
                "status": "Optional status value.",
                "in_progress": "Optional boolean; defaults to true.",
                "notes": "Optional notes.",
            },
        })
    except LookupError:
        pass
    try:
        apps.get_model("web", "NotificationRule")
        actions.append({
            "tool": "disable_notification",
            "description": "Disable an existing notification rule in the app.",
            "requires_confirmation": True,
            "args": {
                "id": "Optional numeric rule id.",
                "name": "Optional rule name if id is unknown.",
            },
        })
        actions.append({
            "tool": "create_notification",
            "description": "Create a notification rule in the app.",
            "requires_confirmation": True,
            "args": {
                "name": "Rule name.",
                "recipient_email": "Destination email address.",
                "resource_type": "One of inventory, jobs, tasks, clients, reports.",
                "schedule_type": "One of once, daily, weekly, monthly.",
                "run_on_date": "Required for once schedules, YYYY-MM-DD.",
                "send_time": "Optional HH:MM.",
                "weekday": "Optional 0-6 for weekly schedules.",
                "day_of_month": "Optional 1-31 for monthly schedules.",
                "subject_template": "Optional subject line.",
                "body_template": "Optional body text.",
            },
        })
    except LookupError:
        pass
    return actions


def _format_table(columns, rows, limit=5):
    if not columns:
        return "No columns returned."
    preview_rows = rows[:limit]
    lines = [" | ".join(str(column) for column in columns)]
    for row in preview_rows:
        lines.append(" | ".join(str(value) for value in row))
    if len(rows) > limit:
        lines.append(f"… {len(rows) - limit} more row(s)")
    return "\n".join(lines)


def _parse_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise ChatWidgetError("Dates must use YYYY-MM-DD.") from exc


def _parse_time(value):
    text = str(value or "").strip()
    if not text:
        return None
    try:
        parsed = time.fromisoformat(text)
        return parsed.replace(second=0, microsecond=0)
    except ValueError as exc:
        raise ChatWidgetError("Times must use HH:MM.") from exc


def _parse_bool(value, *, default=False):
    if value in (None, ""):
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "y", "on"}:
        return True
    if text in {"0", "false", "no", "n", "off"}:
        return False
    raise ChatWidgetError("Boolean values must be true/false.")


def execute_copilot_action(action):
    if not isinstance(action, dict):
        raise ChatWidgetError("No action was provided.")
    tool = str(action.get("tool") or "").strip()
    args = action.get("args") or {}
    if not isinstance(args, dict):
        raise ChatWidgetError("Action arguments must be an object.")

    if tool == "query_data":
        if build_report_query is None or execute_report_sql is None:
            raise ChatWidgetError("Report assistant is not available in this app yet.")
        prompt = str(args.get("prompt") or args.get("question") or "").strip()
        if not prompt:
            raise ChatWidgetError("query_data needs a prompt.")
        query = build_report_query(prompt)
        result = execute_report_sql(query["sql"])
        preview = _format_table(result.get("columns") or [], result.get("rows") or [])
        summary = query.get("summary") or f"Returned {result.get('row_count', 0)} row(s)."
        return {
            "reply": f"{query.get('title') or 'Query result'}\n{summary}\n\n{preview}",
            "result": {
                "title": query.get("title") or "Query result",
                "summary": summary,
                "sql": result.get("sql") or query.get("sql"),
                "row_count": result.get("row_count", 0),
                "columns": result.get("columns") or [],
                "rows": result.get("rows") or [],
            },
        }

    if tool == "create_task":
        try:
            Task = apps.get_model("web", "Task")
        except LookupError as exc:
            raise ChatWidgetError("This app does not have a Task model.") from exc
        title = str(args.get("title") or "").strip()
        if not title:
            raise ChatWidgetError("create_task needs a title.")
        task = Task.objects.create(
            title=title,
            job=str(args.get("job") or "").strip(),
            assignee=str(args.get("assignee") or "").strip(),
            due_date=_parse_date(args.get("due_date")),
            notes=str(args.get("notes") or "").strip(),
        )
        return {
            "reply": f"Created task #{task.pk}: {task.title}",
            "result": {"id": task.pk, "title": task.title},
        }

    if tool == "create_client":
        try:
            Client = apps.get_model("web", "Client")
        except LookupError as exc:
            raise ChatWidgetError("This app does not have a Client model.") from exc
        name = str(args.get("name") or "").strip()
        if not name:
            raise ChatWidgetError("create_client needs a name.")
        client = Client.objects.create(
            name=name,
            primary_contact=str(args.get("primary_contact") or "").strip(),
            email=str(args.get("email") or "").strip(),
            status=str(args.get("status") or "").strip(),
            in_progress=_parse_bool(args.get("in_progress"), default=True),
            notes=str(args.get("notes") or "").strip(),
        )
        return {
            "reply": f"Created client #{client.pk}: {client.name}",
            "result": {"id": client.pk, "name": client.name},
        }

    if tool == "disable_notification":
        try:
            NotificationRule = apps.get_model("web", "NotificationRule")
        except LookupError as exc:
            raise ChatWidgetError("This app does not have notification rules.") from exc
        rule_id = args.get("id")
        name = str(args.get("name") or "").strip()
        rule = None
        if rule_id not in (None, ""):
            try:
                rule = NotificationRule.objects.get(pk=int(rule_id))
            except (TypeError, ValueError) as exc:
                raise ChatWidgetError("disable_notification id must be numeric.") from exc
            except NotificationRule.DoesNotExist as exc:
                raise ChatWidgetError(f"No notification rule found with id {rule_id}.") from exc
        elif name:
            matches = list(NotificationRule.objects.filter(name__iexact=name)[:2])
            if not matches:
                matches = list(NotificationRule.objects.filter(name__icontains=name).order_by("name")[:2])
            if not matches:
                raise ChatWidgetError(f'No notification rule found matching "{name}".')
            if len(matches) > 1:
                raise ChatWidgetError(f'Multiple notification rules match "{name}". Use the rule id instead.')
            rule = matches[0]
        else:
            raise ChatWidgetError("disable_notification needs an id or name.")
        rule.enabled = False
        rule.save(update_fields=["enabled", "updated_at"])
        if sync_rule_schedule is not None:
            sync_rule_schedule(rule)
        return {
            "reply": f"Disabled notification rule #{rule.pk}: {rule.name}",
            "result": {"id": rule.pk, "name": rule.name, "enabled": rule.enabled},
        }

    if tool == "create_notification":
        try:
            NotificationRule = apps.get_model("web", "NotificationRule")
        except LookupError as exc:
            raise ChatWidgetError("This app does not have notification rules.") from exc
        name = str(args.get("name") or "").strip()
        recipient_email = str(args.get("recipient_email") or "").strip()
        if not name or not recipient_email:
            raise ChatWidgetError("create_notification needs a name and recipient_email.")
        resource_type = str(args.get("resource_type") or NotificationRule.ResourceType.REPORTS).strip() or NotificationRule.ResourceType.REPORTS
        schedule_type = str(args.get("schedule_type") or NotificationRule.ScheduleType.DAILY).strip() or NotificationRule.ScheduleType.DAILY
        run_on_date = _parse_date(args.get("run_on_date"))
        send_time = _parse_time(args.get("send_time"))
        weekday = args.get("weekday") if args.get("weekday") not in (None, "") else None
        day_of_month = args.get("day_of_month") if args.get("day_of_month") not in (None, "") else None
        if schedule_type == NotificationRule.ScheduleType.ONCE and not run_on_date:
            raise ChatWidgetError("One-time notifications need run_on_date in YYYY-MM-DD format.")
        if schedule_type == NotificationRule.ScheduleType.WEEKLY and weekday in (None, ""):
            raise ChatWidgetError("Weekly notifications need weekday (0-6).")
        if schedule_type == NotificationRule.ScheduleType.MONTHLY and not day_of_month:
            raise ChatWidgetError("Monthly notifications need day_of_month (1-31).")
        rule = NotificationRule.objects.create(
            name=name,
            recipient_email=recipient_email,
            resource_type=resource_type,
            schedule_type=schedule_type,
            run_on_date=run_on_date,
            send_time=send_time,
            weekday=weekday,
            day_of_month=day_of_month,
            subject_template=str(args.get("subject_template") or "").strip(),
            body_template=str(args.get("body_template") or "").strip(),
            enabled=True,
        )
        if sync_rule_schedule is not None:
            sync_rule_schedule(rule)
        return {
            "reply": f"Created notification rule #{rule.pk}: {rule.name}",
            "result": {"id": rule.pk, "name": rule.name},
        }

    raise ChatWidgetError(f"Unsupported copilot action: {tool}")


def chat(message, history):
    if not widget_enabled():
        raise ChatWidgetError("Chat widget is not configured yet.")
    message = str(message or "").strip()
    if not message:
        raise ChatWidgetError("Enter a message first.")
    history = normalize_history(history)
    status, raw, payload = _post_json(
        widget_gateway_url(),
        {
            "message": message,
            "history": history,
            "app_context": build_app_context(message),
            "available_actions": available_actions(),
        },
        {"X-SaaSClaw-Project-Token": widget_gateway_token()},
    )
    if status >= 400:
        error_message = ((payload or {{}}).get("error") or raw or "Gateway request failed.")[:300]
        raise ChatWidgetError(error_message)
    if not isinstance(payload, dict):
        raise ChatWidgetError("SaaSClaw gateway returned an invalid response.")
    proposed_action = payload.get("proposed_action") if isinstance(payload.get("proposed_action"), dict) else None
    if proposed_action and not proposed_action.get("requires_confirmation"):
        action_result = execute_copilot_action(proposed_action)
        return {
            "reply": str(action_result.get("reply") or "").strip(),
            "provider": str(payload.get("provider") or "saasclaw").strip() or "saasclaw",
            "model": str(payload.get("model") or "").strip(),
            "action_result": action_result.get("result") or {{}},
        }
    if not (payload.get("reply") or "").strip() and not proposed_action:
        raise ChatWidgetError("SaaSClaw gateway returned an empty response.")
    return {
        "reply": str(payload.get("reply") or "").strip(),
        "provider": str(payload.get("provider") or "saasclaw").strip() or "saasclaw",
        "model": str(payload.get("model") or "").strip(),
        "proposed_action": proposed_action,
    }


def embed_script(iframe_url, button_label):
    config = json.dumps({"iframeUrl": iframe_url, "buttonLabel": button_label or "Chat"})
    return f"""(() => {{
  const config = {config};
  const currentScript = document.currentScript;
  const position = (currentScript && currentScript.dataset.position) === 'left' ? 'left' : 'right';
  const wrapper = document.createElement('div');
  wrapper.style.position = 'fixed';
  wrapper.style.bottom = '24px';
  wrapper.style[position] = '24px';
  wrapper.style.zIndex = '2147483000';
  wrapper.style.display = 'flex';
  wrapper.style.flexDirection = 'column';
  wrapper.style.alignItems = position === 'left' ? 'flex-start' : 'flex-end';
  wrapper.style.gap = '12px';

  const iframe = document.createElement('iframe');
  iframe.src = config.iframeUrl + (config.iframeUrl.includes('?') ? '&' : '?') + 'embedded=1';
  iframe.title = config.buttonLabel;
  iframe.style.width = 'min(380px, calc(100vw - 32px))';
  iframe.style.height = 'min(640px, calc(100vh - 110px))';
  iframe.style.border = '0';
  iframe.style.borderRadius = '18px';
  iframe.style.boxShadow = '0 20px 60px rgba(0,0,0,0.28)';
  iframe.style.background = '#08101d';
  iframe.style.display = 'none';

  const button = document.createElement('button');
  button.type = 'button';
  button.textContent = config.buttonLabel;
  button.setAttribute('aria-expanded', 'false');
  button.style.border = '0';
  button.style.borderRadius = '999px';
  button.style.padding = '14px 18px';
  button.style.background = 'linear-gradient(135deg, #5ea3ff, #7c5cff)';
  button.style.color = '#fff';
  button.style.font = '700 14px Inter, system-ui, sans-serif';
  button.style.cursor = 'pointer';
  button.style.boxShadow = '0 10px 30px rgba(94,163,255,0.35)';

  button.addEventListener('click', () => {{
    const open = iframe.style.display !== 'none';
    iframe.style.display = open ? 'none' : 'block';
    button.setAttribute('aria-expanded', open ? 'false' : 'true');
  }});

  wrapper.appendChild(iframe);
  wrapper.appendChild(button);
  document.body.appendChild(wrapper);
}})();"""
