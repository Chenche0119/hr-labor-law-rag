"""Add custom entity types to the Dialogflow CX agent and annotate intents.

Creates five entity types (or updates them if they already exist), adds the
matching parameters to each query intent, and re-annotates the intents'
training phrases so Dialogflow extracts the values (for example the day type
in "休息日加班工資怎麼算"). The extracted values arrive in the webhook request
under intentInfo.parameters; the RAG answer does not depend on them.

Usage (same credentials as setup_dialogflow_cx.py):

  uv run --no-project --with google-cloud-dialogflow-cx \
      python scripts/setup_dialogflow_entities.py --project MY_PROJECT

Add --dry-run to print the plan without calling Google.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from google.cloud import dialogflowcx_v3 as cx  # noqa: E402
from google.protobuf import field_mask_pb2  # noqa: E402
from setup_dialogflow_cx import INTENTS, LANG, build_intent  # noqa: E402

# entity type -> {canonical value: [synonyms]}
ENTITIES: dict[str, dict[str, list[str]]] = {
    # 假別
    "leave_type": {
        "特別休假": ["特別休假", "特休假", "特休", "年假"],
        "病假": ["病假", "請病假", "生病請假"],
        "事假": ["事假", "請事假"],
        "婚假": ["婚假"],
        "喪假": ["喪假"],
        "產假": ["產假", "生產假"],
        "陪產檢及陪產假": ["陪產假", "陪產檢假"],
        "家庭照顧假": ["家庭照顧假"],
    },
    # 出勤日類型（勞基法第 36、37、39 條）
    "workday_type": {
        "平日": ["平日", "平常日", "上班日", "工作日"],
        "休息日": ["休息日"],
        "例假日": ["例假日", "例假"],
        "國定假日": [
            "國定假日", "國定假", "紀念日", "節日", "春節", "端午節", "中秋節",
        ],
    },
    # 終止契約方式
    "termination_type": {
        "資遣": ["資遣", "裁員", "遣散"],
        "解僱": ["解僱", "解雇", "開除", "炒魷魚"],
        "終止契約": ["終止契約", "終止勞動契約", "終止僱傭契約"],
        "退休": ["退休", "強制退休", "自請退休"],
        "離職": ["離職", "辭職", "自請離職"],
    },
    # 薪資與給付項目
    "wage_item": {
        "加班費": ["加班費", "加班工資", "延長工時工資", "加班薪資"],
        "資遣費": ["資遣費"],
        "預告工資": ["預告工資", "預告期工資"],
        "基本工資": ["基本工資", "最低工資", "最低薪資"],
        "工資": ["工資", "底薪", "本薪", "薪水", "薪資"],
        "獎金": ["獎金", "年終獎金", "績效獎金"],
        "退休金": ["退休金", "勞退"],
        "特休折算工資": ["折算工資", "特休工資", "特休折現"],
    },
    # 工作型態（僱傭、承攬、委任的判斷）
    "worker_role": {
        "外送員": ["外送員", "外送員工", "外送平台"],
        "保險業務員": ["保險業務員", "保險業務"],
        "司機": ["司機", "計程車司機", "貨運司機"],
        "平台工作者": ["平台工作者", "零工", "接案平台"],
        "接案者": ["接案的人", "接案者", "自由工作者", "承攬人"],
        "實習生": ["實習生", "實習"],
        "派遣勞工": ["派遣勞工", "派遣員工", "派遣"],
        "部分工時": ["部分工時", "兼職", "工讀生", "計時人員"],
    },
}

# intent -> entity types (parameter id = entity type name) used in that intent
INTENT_PARAMS: dict[str, list[str]] = {
    "query_annual_leave": ["leave_type", "wage_item"],
    "query_overtime_pay": ["workday_type", "wage_item"],
    "query_termination": ["termination_type", "wage_item"],
    "query_wage_adjustment": ["wage_item"],
    "query_employment_relation": ["worker_role"],
}


def annotate(
    phrase: str, entity_types: list[str]
) -> list[tuple[str, str | None]]:
    """Split a phrase into (text, parameter_id or None) parts.

    Longest surface form wins, so "資遣費" matches wage_item rather than the
    shorter "資遣" of termination_type.
    """
    surfaces = sorted(
        (
            (s, et)
            for et in entity_types
            for syns in ENTITIES[et].values()
            for s in syns
        ),
        key=lambda x: -len(x[0]),
    )
    parts: list[tuple[str, str | None]] = []
    buf = ""
    i = 0
    while i < len(phrase):
        hit = next(
            ((s, et) for s, et in surfaces if phrase.startswith(s, i)), None
        )
        if hit is None:
            buf += phrase[i]
            i += 1
            continue
        if buf:
            parts.append((buf, None))
            buf = ""
        parts.append((hit[0], hit[1]))
        i += len(hit[0])
    if buf:
        parts.append((buf, None))
    return parts


def build_entity_type(name: str) -> cx.EntityType:
    return cx.EntityType(
        display_name=name,
        kind=cx.EntityType.Kind.KIND_MAP,
        auto_expansion_mode=cx.EntityType.AutoExpansionMode.AUTO_EXPANSION_MODE_UNSPECIFIED,
        entities=[
            cx.EntityType.Entity(value=value, synonyms=syns)
            for value, syns in ENTITIES[name].items()
        ],
        enable_fuzzy_extraction=False,
    )


def annotated_intent(
    intent_name: str, entity_names: dict[str, str]
) -> cx.Intent:
    """The query intent with parameters and annotated training phrases."""
    types = INTENT_PARAMS[intent_name]
    intent = build_intent(intent_name, [])
    for et in types:
        intent.parameters.append(
            cx.Intent.Parameter(id=et, entity_type=entity_names.get(et, et))
        )
    for phrase in INTENTS[intent_name]:
        parts = [
            cx.Intent.TrainingPhrase.Part(text=t, parameter_id=pid or "")
            for t, pid in annotate(phrase, types)
        ]
        intent.training_phrases.append(
            cx.Intent.TrainingPhrase(parts=parts, repeat_count=1)
        )
    return intent


def describe() -> None:
    for name, values in ENTITIES.items():
        n_syn = sum(len(s) for s in values.values())
        print(f"  entity {name:<18} {len(values)} values, {n_syn} synonyms")
    for intent, types in INTENT_PARAMS.items():
        hits = sum(
            any(pid for _, pid in annotate(p, types))
            for p in INTENTS[intent]
        )
        print(
            f"  intent {intent:<28} params={types} "
            f"annotated {hits}/{len(INTENTS[intent])} phrases"
        )


def run(args: argparse.Namespace) -> None:
    options = None
    if args.location != "global":
        options = {
            "api_endpoint": f"{args.location}-dialogflow.googleapis.com"
        }
    parent = f"projects/{args.project}/locations/{args.location}"
    agents = cx.AgentsClient(client_options=options)
    agent = next(
        (a for a in agents.list_agents(parent=parent)
         if a.display_name == args.agent_name),
        None,
    )
    if agent is None:
        raise SystemExit(f"Agent '{args.agent_name}' not found in {parent}")

    et_client = cx.EntityTypesClient(client_options=options)
    existing = {
        e.display_name: e
        for e in et_client.list_entity_types(
            request={"parent": agent.name, "language_code": LANG}
        )
    }
    entity_names: dict[str, str] = {}
    for name in ENTITIES:
        desired = build_entity_type(name)
        if name in existing:
            desired.name = existing[name].name
            et_client.update_entity_type(
                request={"entity_type": desired, "language_code": LANG}
            )
            entity_names[name] = desired.name
            print(f"updated entity  {name}")
        else:
            created = et_client.create_entity_type(
                request={
                    "parent": agent.name,
                    "entity_type": desired,
                    "language_code": LANG,
                }
            )
            entity_names[name] = created.name
            print(f"created entity  {name}")

    intents = cx.IntentsClient(client_options=options)
    by_name = {
        i.display_name: i
        for i in intents.list_intents(
            request={"parent": agent.name, "language_code": LANG}
        )
    }
    for intent_name in INTENT_PARAMS:
        if intent_name not in by_name:
            print(f"skip intent {intent_name}: not found")
            continue
        desired = annotated_intent(intent_name, entity_names)
        desired.name = by_name[intent_name].name
        intents.update_intent(
            request={
                "intent": desired,
                "language_code": LANG,
                "update_mask": field_mask_pb2.FieldMask(
                    paths=["parameters", "training_phrases"]
                ),
            }
        )
        print(f"annotated intent {intent_name}")
    print("\nDone. Reload the console to see Manage > Entity types.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--project")
    p.add_argument("--location", default="global")
    p.add_argument("--agent-name", default="HR勞動法規查詢AI")
    p.add_argument("--dry-run", action="store_true")
    args = p.parse_args()
    if args.dry_run:
        describe()
        for intent in INTENT_PARAMS:
            annotated_intent(intent, {})
        print("dry run only; nothing was sent to Google.")
        return
    if not args.project:
        p.error("--project is required (or use --dry-run)")
    run(args)


if __name__ == "__main__":
    main()
