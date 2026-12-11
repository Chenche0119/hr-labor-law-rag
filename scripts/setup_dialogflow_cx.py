"""Create the Dialogflow CX agent for the HR labor-law bot.

Creates, in one run:
  1. an agent (zh-tw) in your GCP project
  2. a webhook pointing at this repo's /dialogflow/webhook endpoint
  3. the five query intents (training phrases below)
  4. routes on the Start page: each intent -> webhook with its tag, and the
     no-match event -> webhook tag "fallback" (Guardrail + Router)

Usage (needs Application Default Credentials: `gcloud auth application-default
login`, and the Dialogflow API enabled on the project):

  uv run --no-project --with google-cloud-dialogflow-cx \
      python scripts/setup_dialogflow_cx.py \
      --project MY_PROJECT --webhook-url https://HOST/dialogflow/webhook

Add --dry-run to build and print everything without calling Google.
"""
import argparse
import os

from google.cloud import dialogflowcx_v3 as cx
from google.protobuf import duration_pb2, field_mask_pb2

LANG = "zh-tw"

# intent display name -> (webhook tag, training phrases)
INTENTS: dict[str, list[str]] = {
    "query_annual_leave": [
        "年資滿一年有幾天特休？",
        "特休假幾天？",
        "特休怎麼計算？",
        "特別休假有幾天",
        "到職半年有特休嗎",
        "特休沒休完要折算工資嗎？",
        "未休完的特休可以換錢嗎",
        "年資三年特休幾天",
        "特休假的天數是怎麼算的",
        "員工年資五年可以休幾天特別休假",
        "特休可以遞延到明年嗎",
        "公司可以指定我什麼時候休特休嗎",
    ],
    "query_overtime_pay": [
        "假日加班要給多少？",
        "加班費怎麼算？",
        "平日加班費怎麼計算",
        "休息日加班工資怎麼算",
        "國定假日加班要加倍嗎",
        "每月加班時數上限是多少",
        "加班一個月最多可以幾小時",
        "延長工時工資的倍數",
        "加班費的計算方式",
        "星期六上班算加班嗎，要付多少錢",
        "加班前兩小時的加班費是多少",
        "例假日出勤要怎麼給錢",
    ],
    "query_termination": [
        "資遣費怎麼算？",
        "公司什麼情況下可以資遣員工？",
        "資遣要提前多久通知",
        "解僱的預告期是幾天",
        "雇主可以隨時終止勞動契約嗎",
        "資遣費的計算公式",
        "年資兩年被資遣可以拿多少資遣費",
        "不適任可以直接解僱嗎",
        "公司虧損可以裁員嗎",
        "終止勞動契約需要符合什麼條件",
        "新制退休金的員工資遣費怎麼算",
        "被資遣要給預告工資嗎",
    ],
    "query_wage_adjustment": [
        "公司可以直接減薪嗎？",
        "雇主可以單方面調降薪資嗎",
        "老闆說要降我的薪水，合法嗎",
        "減薪需要員工同意嗎",
        "調薪要符合哪些條件",
        "公司可以不經同意調整工資嗎",
        "薪水被砍了怎麼辦",
        "雇主調降工資的限制",
        "公司說要把底薪改成獎金，可以嗎",
        "調整薪資結構需要通知員工嗎",
        "不同意減薪可以請求資遣費嗎",
        "最低工資是多少，公司可以低於它嗎",
    ],
    "query_employment_relation": [
        "外送員算不算勞工？",
        "承攬跟僱傭關係怎麼區分？",
        "委任和僱傭有什麼不同",
        "怎麼判斷是不是勞工",
        "保險業務員是僱傭還是承攬",
        "平台工作者算勞工嗎",
        "什麼是勞動契約的從屬性",
        "司機和公司是承攬還是僱傭",
        "接案的人適用勞基法嗎",
        "公司叫我簽承攬契約，我算勞工嗎",
        "怎麼判斷勞工身分",
        "實習生算不算勞基法的勞工",
        "委任契約的勞健保規定",
        "委任契約要不要投保勞保",
        "簽委任契約的人有勞保和健保嗎",
        "承攬人的勞健保怎麼處理",
        "承攬契約需要幫對方加保嗎",
        "公司可以用委任契約來省勞健保嗎",
        "委任關係適用勞基法嗎",
        "經理人是委任還是僱傭",
    ],
}

WELCOME_PHRASES = ["你好", "哈囉", "嗨", "您好", "開始"]
WELCOME_MESSAGE = (
    "您好，我是企業 HR 勞動法規查詢 AI。\n"
    "請用自然語言提問，例如：「特休假幾天？」「加班費怎麼算？」"
    "「外送員算不算勞工？」\n"
    "本服務僅供資訊參考，不構成正式法律意見。"
)


def text_fulfillment(text: str) -> cx.Fulfillment:
    return cx.Fulfillment(
        messages=[
            cx.ResponseMessage(text=cx.ResponseMessage.Text(text=[text]))
        ]
    )


def webhook_fulfillment(webhook_name: str, tag: str) -> cx.Fulfillment:
    return cx.Fulfillment(webhook=webhook_name, tag=tag)


def build_intent(display_name: str, phrases: list[str]) -> cx.Intent:
    return cx.Intent(
        display_name=display_name,
        training_phrases=[
            cx.Intent.TrainingPhrase(
                parts=[cx.Intent.TrainingPhrase.Part(text=p)], repeat_count=1
            )
            for p in phrases
        ],
    )


def build_webhook(uri: str, secret: str) -> cx.Webhook:
    service = cx.Webhook.GenericWebService(uri=uri)
    if secret:
        service.request_headers = {"X-Webhook-Secret": secret}
    return cx.Webhook(
        display_name="hr-labor-law-rag",
        generic_web_service=service,
        # CX allows up to 30s; the default 5s is too short for LLM answers.
        timeout=duration_pb2.Duration(seconds=30),
    )


def build_routes(
    intent_names: dict[str, str], webhook_name: str
) -> list[cx.TransitionRoute]:
    """One route per query intent: call the webhook, stay on the page."""
    return [
        cx.TransitionRoute(
            intent=intent_names[name],
            trigger_fulfillment=webhook_fulfillment(webhook_name, name),
        )
        for name in INTENTS
    ]


def build_fallback_handler(webhook_name: str) -> cx.EventHandler:
    return cx.EventHandler(
        event="sys.no-match-default",
        trigger_fulfillment=webhook_fulfillment(webhook_name, "fallback"),
    )


def merge_flow(
    flow: cx.Flow,
    routes: list[cx.TransitionRoute],
    fallback: cx.EventHandler,
    welcome_intent: str | None,
) -> cx.Flow:
    """Add our routes to the Start page, keeping any existing ones."""
    ours = {r.intent for r in routes}
    kept = [r for r in flow.transition_routes if r.intent not in ours]
    for r in kept:
        if welcome_intent and r.intent == welcome_intent:
            r.trigger_fulfillment = text_fulfillment(WELCOME_MESSAGE)
    del flow.transition_routes[:]
    flow.transition_routes.extend(kept + routes)

    handlers = [
        h for h in flow.event_handlers if h.event != fallback.event
    ]
    del flow.event_handlers[:]
    flow.event_handlers.extend(handlers + [fallback])
    return flow


def describe(
    routes: list[cx.TransitionRoute], fallback: cx.EventHandler
) -> None:
    for r in routes:
        print(f"  route  {r.intent.rsplit('/', 1)[-1]:<28} "
              f"-> webhook tag={r.trigger_fulfillment.tag}")
    print(f"  event  {fallback.event:<28} "
          f"-> webhook tag={fallback.trigger_fulfillment.tag}")


def dry_run(webhook_url: str, secret: str) -> None:
    webhook = build_webhook(webhook_url, secret)
    fake_ids = {n: f"intents/{n}" for n in INTENTS}
    routes = build_routes(fake_ids, "webhooks/hr-labor-law-rag")
    fallback = build_fallback_handler("webhooks/hr-labor-law-rag")
    print(f"webhook uri={webhook.generic_web_service.uri} "
          f"timeout={webhook.timeout.seconds}s "
          f"secret_header={'yes' if secret else 'no'}")
    for name, phrases in INTENTS.items():
        build_intent(name, phrases)
        print(f"  intent {name:<28} {len(phrases)} training phrases")
    describe(routes, fallback)
    print("dry run only; nothing was sent to Google.")


def run(args: argparse.Namespace, secret: str) -> None:
    options = None
    if args.location != "global":
        options = {
            "api_endpoint": f"{args.location}-dialogflow.googleapis.com"
        }
    parent = f"projects/{args.project}/locations/{args.location}"

    agents = cx.AgentsClient(client_options=options)
    for a in agents.list_agents(parent=parent):
        if a.display_name == args.agent_name:
            raise SystemExit(
                f"Agent '{args.agent_name}' already exists ({a.name}). "
                "Delete it in the console or use --agent-name."
            )
    agent = agents.create_agent(
        parent=parent,
        agent=cx.Agent(
            display_name=args.agent_name,
            default_language_code=LANG,
            time_zone="Asia/Taipei",
            description="企業 HR 勞動法規查詢 AI（RAG webhook）",
        ),
    )
    print(f"created agent   {agent.name}")

    webhook = cx.WebhooksClient(client_options=options).create_webhook(
        parent=agent.name, webhook=build_webhook(args.webhook_url, secret)
    )
    print(f"created webhook {webhook.name}")

    intents_client = cx.IntentsClient(client_options=options)
    intent_names: dict[str, str] = {}
    for name, phrases in INTENTS.items():
        created = intents_client.create_intent(
            request={
                "parent": agent.name,
                "intent": build_intent(name, phrases),
                "language_code": LANG,
            }
        )
        intent_names[name] = created.name
        print(f"created intent  {name}")

    welcome = None
    for i in intents_client.list_intents(
        request={"parent": agent.name, "language_code": LANG}
    ):
        if i.display_name == "Default Welcome Intent":
            welcome = i
    if welcome is not None:
        welcome.training_phrases.extend(
            build_intent("w", WELCOME_PHRASES).training_phrases
        )
        intents_client.update_intent(
            request={
                "intent": welcome,
                "language_code": LANG,
                "update_mask": field_mask_pb2.FieldMask(
                    paths=["training_phrases"]
                ),
            }
        )

    flows = cx.FlowsClient(client_options=options)
    flow = flows.get_flow(
        request={"name": agent.start_flow, "language_code": LANG}
    )
    routes = build_routes(intent_names, webhook.name)
    fallback = build_fallback_handler(webhook.name)
    merge_flow(flow, routes, fallback, welcome.name if welcome else None)
    flows.update_flow(
        request={
            "flow": flow,
            "language_code": LANG,
            "update_mask": field_mask_pb2.FieldMask(
                paths=["transition_routes", "event_handlers"]
            ),
        }
    )
    describe(routes, fallback)
    print("\nDone. Open the agent in the console and use Test Agent:")
    print(
        f"https://dialogflow.cloud.google.com/cx/{agent.name}/flows"
    )


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--project", help="GCP project id")
    p.add_argument("--location", default="global")
    p.add_argument("--agent-name", default="HR勞動法規查詢AI")
    p.add_argument(
        "--webhook-url",
        default="https://example.invalid/dialogflow/webhook",
        help="public HTTPS URL of /dialogflow/webhook",
    )
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()

    secret = os.getenv("WEBHOOK_SECRET", "")
    if args.dry_run:
        dry_run(args.webhook_url, secret)
        return
    if not args.project:
        p.error("--project is required (or use --dry-run)")
    if not args.webhook_url.startswith("https://") or "invalid" in (
        args.webhook_url
    ):
        p.error("--webhook-url must be a real https:// URL")
    run(args, secret)


if __name__ == "__main__":
    main()
