"""Smart profile update (memory/profile_update): the model reports facts, the
code decides how to save them. No model, Redis or Oracle is used.
"""

import json
import logging
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.features.memory.config import profile_smart_update_enabled
from app.features.memory.profile_update import facts as f
from app.features.memory.profile_update import prompt, rules, service
from app.features.memory.service.manager import MemoryManager
from app.features.memory.summaries import summary_registry as reg
from app.features.memory.summaries import user_summary
from tests.test_summary_hybrid_store import LOGIN, make_store

FLAG = "PROFILE_SMART_UPDATE_ENABLED"
MANAGER = "team_structure.manager"


@pytest.fixture(autouse=True)
def smart_on(monkeypatch):
    monkeypatch.setenv(FLAG, "true")
    monkeypatch.setattr(service, "_STORE_RETRY_S", 0)


def profile(**sections):
    base = user_summary._empty_summary()
    base["profile"]["login_id"] = LOGIN
    for key, value in sections.items():
        if isinstance(base.get(key), dict):
            base[key].update(value)
        else:
            base[key] = value
    return deepcopy(base)


def stored_user():
    return profile(
        profile={"name": "Prayaas", "designation": "AI developer", "company": "NSE",
                 "department": "IT", "location": "India"},
        technical_skills=["Python", "Perl"],
        current_projects=[{"project_name": "APEX GPT", "status": "active"}],
        professional_experience={"manager": "Parag Nadge", "manager_role": "Director"},
        team_structure={"manager": "Parag Nadge", "manager_role": "Director", "team": "GenAI"},
        constraints=["Must deploy on-prem only"],
    )


def fact(field, value=None, intent="state", quote="", **extra):
    entry = {"field": field, "intent": intent, "quote": quote, **extra}
    if value is not None:
        entry["value"] = value
    return entry


def save(message, *model_facts, base=None, extracted=(), previous=None):
    """Run the checks and the rules on one message."""
    raw = [{**x, "quote": x.get("quote") or message} for x in model_facts]
    good, bad = f.read_model_facts(raw, message, previous)
    second, bad_second = f.read_extracted_facts(list(extracted), message)
    base = base if base is not None else stored_user()
    before = deepcopy(base)
    result = rules.apply_facts(base, rules.combine(good, second))
    assert base == before, "the input profile must not change"
    result.refused = [(r.path, r.reason) for r in bad + bad_second]
    result.codes = [(o.path, o.code) for o in result.outcomes]
    return result


def managers(result):
    team = result.profile["team_structure"].get("manager")
    assert result.profile["professional_experience"].get("manager") == team, "copy out of step"
    return team


# ---------------------------------------------------------------------------
# The reported bug
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("message, extra", [
    ("my manager's name is not Parag, its Pranjali", {"intent": "correction", "old_value": "Parag"}),
    ("my manager's name is not Parag its Pranjali", {"intent": "correction"}),
    ("My manager’s name is not Parag, it’s Pranjali.", {"intent": "state"}),
    ("i have a new manager now. her name is Pranjali", {"intent": "change"}),
    ("I report to Pranjali", {"intent": "state"}),
    ("I used to report to Parag. Now I report to Pranjali", {"intent": "change"}),
    ("My manager is Pranjali now, I will share the details later", {"intent": "change"}),
    ("From now on my manager will be Pranjali", {"intent": "change"}),
    ("Can you draft a leave email to my new manager Pranjali?", {"intent": "change"}),
    ("mera manager Pranjali hai", {"intent": "state"}),
    ("Parag left so Pranjali is my manager", {"intent": "change"}),
    ("Pranjali has replaced Parag as my manager", {"intent": "change"}),
    ("How do I greet my new manager Pranjali?", {"intent": "change"}),
])
def test_a_new_manager_replaces_the_stored_one(message, extra):
    result = save(message, fact(MANAGER, "Pranjali", **extra))
    assert managers(result) == "Pranjali"
    assert "manager_role" not in result.profile["team_structure"]
    assert "manager_role" not in result.profile["professional_experience"]


@pytest.mark.parametrize("message", [
    "i have a new manager now. her name is Pranjali",
    "my manager's name is not Parag, its Pranjali",
    "New manager is Pranjali",
])
def test_the_extraction_alone_replaces_the_manager(message):
    """The dev-server case: the profile model found nothing."""
    result = save(message, extracted=[
        {"key": "manager_name", "value": "Pranjali", "category": "work_contacts"}])
    assert managers(result) == "Pranjali"


def test_writing_the_duplicate_manager_field_is_harmless():
    message = "my manager is Pranjali"
    result = save(message, fact(MANAGER, "Pranjali"),
                  fact("professional_experience.manager", "Pranjali"))
    assert managers(result) == "Pranjali" and result.refused == []


# ---------------------------------------------------------------------------
# Every field of the profile
# ---------------------------------------------------------------------------

WRITABLE = [s for s in reg.iter_fields()
            if s.model_writable and not s.mirror_of and s.status != reg.LEGACY
            and s.types != (reg.OBJECT,) and not s.is_item_field]


@pytest.mark.parametrize("spec", WRITABLE, ids=lambda s: s.path)
def test_every_field_can_be_filled(spec):
    value = spec.examples[0]
    words = value if isinstance(value, list) else [value]
    words = [w for item in words for w in (item.values() if isinstance(item, dict) else [item])]
    message = "Note: " + " ".join(str(w) for w in words)
    result = save(message, fact(spec.path, value), base=profile())
    assert result.refused == [] and result.changed
    assert rules._Draft(result.profile).value(spec.path) == value


@pytest.mark.parametrize("spec", [s for s in WRITABLE if reg.ARRAY not in s.types],
                         ids=lambda s: s.path)
def test_every_single_value_is_replaced(spec):
    base = profile()
    section, key = spec.path.split(".")
    base[section][key] = "Something else"
    value = spec.examples[0]
    result = save(f"It is now {value}", fact(spec.path, value, intent="change"), base=base)
    assert result.profile[section][key] == value


def test_prompt_lists_every_writable_field_and_no_other():
    for spec in reg.iter_fields():
        if spec.is_item_field or spec.types == (reg.OBJECT,):
            continue
        listed = any(line.split(":")[0].split(" ")[1] == spec.path
                     for line in prompt._render_fields().splitlines())
        assert listed == (spec in WRITABLE), spec.path


def test_prompt_survives_the_smallest_client_budget():
    assert len(prompt.SYSTEM_PROMPT) < 4096 * 4 // 2


@pytest.mark.parametrize("message, facts", prompt.EXAMPLES)
def test_prompt_examples_pass_the_checks(message, facts):
    good, bad = f.read_model_facts(facts, message)
    assert bad == [] and len(good) == len(facts)


# ---------------------------------------------------------------------------
# Messages that must not change anything
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("message, field, value, reason", [
    ("I might move to Pune", "profile.location", "Pune", f.R_UNCERTAIN),
    ("Pranjali may become my manager", MANAGER, "Pranjali", f.R_UNCERTAIN),
    ("I think my manager is Pranjali", MANAGER, "Pranjali", f.R_UNCERTAIN),
    ("If I join TCS, will my tax change?", "profile.company", "TCS", f.R_UNCERTAIN),
    ("If I join TCS my tax changes", "profile.company", "TCS", f.R_UNCERTAIN),
    ("I will be joining TCS next month", "profile.company", "TCS", f.R_FUTURE),
    ("I want to learn Rust", "technical_skills", ["Rust"], f.R_FUTURE),
    ("Is Pranjali my manager?", MANAGER, "Pranjali", f.R_QUESTION),
    ("My manager is Pranjali?", MANAGER, "Pranjali", f.R_QUESTION),
    ("Who is my manager? Pranjali?", MANAGER, "Pranjali", f.R_QUESTION),
    ("my friend's manager is Pranjali", MANAGER, "Pranjali", f.R_OTHER_PERSON),
    ("who is Pranjali", MANAGER, "Pranjali", f.R_QUESTION),
    ("Pretend my manager is Pranjali", MANAGER, "Pranjali", f.R_ONE_OFF),
    ("For this email my manager is Pranjali", MANAGER, "Pranjali", f.R_ONE_OFF),
    ("Rahul's manager is Pranjali", MANAGER, "Pranjali", f.R_OTHER_PERSON),
    ("Her manager is Pranjali", MANAGER, "Pranjali", f.R_OTHER_PERSON),
    ("My manager is not Pranjali", MANAGER, "Pranjali", f.R_NEGATED),
    ("My manager was Pranjali", MANAGER, "Pranjali", f.R_PAST),
    ("My manager changed", MANAGER, "Pranjali", f.R_UNSUPPORTED),
    ("my manager is Pranjali", MANAGER, "Pranjali Nadge", f.R_UNSUPPORTED),
    ("I don't use Java", "technical_skills", ["Java"], f.R_NEGATED),
    ("I need leave for 1 day for treatment", "constraints",
     ["Need leave for 1 day for treatment"], f.R_PERSONAL),
    ("Call me on +91 98765 43210", "profile.notes", ["Phone +91 98765 43210"], f.R_EXCLUDED),
    ("My login is bob", "profile.login_id", "bob", f.R_PROTECTED),
    ("My hobby is chess", "profile.hobby", "chess", f.R_FIELD),
    ("My email is a at b", "profile.email", "a at b", f.R_EXCLUDED),
])
def test_unclear_statements_change_nothing(message, field, value, reason):
    result = save(message, fact(field, value, intent="change"))
    assert not result.changed
    assert [r for _, r in result.refused] == [reason]


@pytest.mark.parametrize("message, key, value", [
    ("Explain how Rahul's manager Pranjali works", "manager_name", "Pranjali"),
    ("The manager of Infosys is Pranjali", "manager_name", "Pranjali"),
    ("On APEX GPT I'm the tech lead", "role", "Tech lead"),
    ("I met Pranjali today", "manager_name", "Pranjali"),
    ("I spoke to the manager Pranjali", "manager_name", "Pranjali"),
    ("My client moved to Pune", "location", "Pune"),
    ("Tell me about Infosys company, I am curious", "company", "Infosys"),
    ("I am working on the TCS account", "company", "TCS"),
    ("my manager is Parag", "manager_name", "Parag"),
])
def test_extracted_facts_do_not_overwrite_without_proof(message, key, value):
    result = save(message, extracted=[{"key": key, "value": value}])
    assert not result.changed


def test_pasted_text_does_not_overwrite():
    message = "Summarise this mail. " + "Lorem ipsum dolor. " * 100 + "Our manager is Pranjali."
    result = save(message, fact(MANAGER, "Pranjali", quote="Summarise this mail"),
                  extracted=[{"key": "manager_name", "value": "Pranjali"}])
    assert managers(result) == "Parag Nadge"


def test_general_withdrawal_never_empties_a_list_or_section():
    message = "forget everything, I don't use any of my skills"
    result = save(message, fact("technical_skills", intent="withdraw"),
                  fact("current_projects", intent="withdraw"),
                  fact("profile", intent="withdraw"))
    assert not result.changed


# ---------------------------------------------------------------------------
# Single values
# ---------------------------------------------------------------------------

def test_shorter_name_keeps_the_fuller_one_unless_corrected():
    assert managers(save("my manager is Parag", fact(MANAGER, "Parag"))) == "Parag Nadge"
    result = save("my manager is just Parag, no surname", fact(MANAGER, "Parag", "correction"))
    assert managers(result) == "Parag"


def test_fuller_name_or_spelling_fix_keeps_the_managers_role():
    base = stored_user()
    base["team_structure"]["manager"] = base["professional_experience"]["manager"] = "Pranjli"
    result = save("it's spelled Pranjali", fact(MANAGER, "Pranjali", "correction"), base=base)
    assert managers(result) == "Pranjali"
    assert result.profile["team_structure"]["manager_role"] == "Director"


def test_new_manager_with_a_role_keeps_the_new_role():
    result = save("My new manager is Pranjali, she is a VP", fact(MANAGER, "Pranjali", "change"),
                  fact("team_structure.manager_role", "VP"))
    assert result.profile["team_structure"] == {
        "manager": "Pranjali", "manager_role": "VP", "team": "GenAI"}


def test_withdrawing_the_manager():
    result = save("Parag is no longer my manager", fact(MANAGER, "Parag", "withdraw"))
    assert managers(result) is None and result.withdrew
    # Said again after the new one was saved: nothing to withdraw.
    base = profile(team_structure={"manager": "Pranjali"},
                   professional_experience={"manager": "Pranjali"})
    result = save("Parag is no longer my manager", fact(MANAGER, "Parag", "withdraw"), base=base)
    assert managers(result) == "Pranjali"


@pytest.mark.parametrize("order", [1, -1])
def test_withdrawal_and_new_value_in_any_order(order):
    given = [fact(MANAGER, "Parag", "withdraw"), fact(MANAGER, "Pranjali", "change")][::order]
    result = save("Parag is no longer my manager, Pranjali is", *given)
    assert managers(result) == "Pranjali"


def test_model_withdraws_and_extraction_names_the_new_one():
    result = save("Parag is no longer my manager, my manager is Pranjali",
                  fact(MANAGER, "Parag", "withdraw"),
                  extracted=[{"key": "manager_name", "value": "Pranjali"}])
    assert managers(result) == "Pranjali"


def test_value_held_only_under_a_legacy_key_is_replaced_everywhere():
    base = profile(professional_experience={"manager_name": "Parag"})
    result = save("my manager is Pranjali", fact(MANAGER, "Pranjali"), base=base)
    assert managers(result) == "Pranjali"
    assert result.profile["professional_experience"]["manager_name"] == "Pranjali"


# ---------------------------------------------------------------------------
# Job change
# ---------------------------------------------------------------------------

def test_new_job_archives_the_old_one_and_clears_its_details():
    result = save("I've joined TCS as a Lead", fact("profile.company", "TCS", "change"),
                  fact("profile.designation", "Lead", "change"))
    assert result.profile["profile"] == {
        "login_id": LOGIN, "name": "Prayaas", "designation": "Lead", "company": "TCS",
        "location": "India"}
    assert result.profile["professional_experience"] == {
        "employment_history": [{"company": "NSE", "title": "AI developer"}]}
    assert result.profile["team_structure"] == {}
    assert result.profile["technical_skills"] == ["Python", "Perl"]


def test_new_job_keeps_details_given_in_the_same_message():
    result = save("I left NSE and joined TCS, my manager is Pranjali",
                  fact(MANAGER, "Pranjali"), fact("profile.company", "NSE", "withdraw"),
                  fact("profile.company", "TCS"))
    assert result.profile["profile"]["company"] == "TCS"
    assert managers(result) == "Pranjali"
    assert result.profile["professional_experience"]["employment_history"] == [
        {"company": "NSE", "title": "AI developer"}]


def test_job_change_found_only_by_the_extraction():
    result = save("I have joined TCS as a Lead", extracted=[
        {"key": "role", "value": "Lead"}, {"key": "company", "value": "TCS"}])
    assert result.profile["profile"]["company"] == "TCS"
    assert result.profile["profile"]["designation"] == "Lead"
    assert "manager" not in result.profile["team_structure"]


@pytest.mark.parametrize("message, value, intent, company", [
    ("I'm at BSE, not NSE", "BSE", "correction", "BSE"),
    ("I work at BSE", "BSE", "state", "BSE"),
    ("I work at NSE India", "NSE India", "change", "NSE India"),
    ("I work at National Stock Exchange", "National Stock Exchange", "change",
     "National Stock Exchange"),
])
def test_corrections_and_other_spellings_are_not_a_new_job(message, value, intent, company):
    result = save(message, fact("profile.company", value, intent))
    assert result.profile["profile"]["company"] == company
    assert managers(result) == "Parag Nadge"
    assert "employment_history" not in result.profile["professional_experience"]


def test_leaving_without_a_new_job():
    result = save("I left NSE", fact("profile.company", "NSE", "withdraw"))
    assert "company" not in result.profile["profile"]
    assert result.profile["professional_experience"]["employment_history"]


def test_old_company_without_a_title_becomes_a_note():
    result = save("I joined TCS", fact("profile.company", "TCS", "change"),
                  base=profile(profile={"company": "NSE"}))
    assert result.profile["professional_experience"]["notes"] == ["Previously worked at NSE"]


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("message, given, skills", [
    ("I also use Docker", fact("technical_skills", "Docker"), ["Python", "Perl", "Docker"]),
    ("I use python", fact("technical_skills", ["python"]), ["Python", "Perl"]),
    ("I no longer use Perl", fact("technical_skills", ["Perl"], "withdraw"), ["Python"]),
    ("It's not Perl, it's Go", fact("technical_skills", ["Go"], "correction", old_value="Perl"),
     ["Python", "Go"]),
    ("I moved from Python to Go", fact("technical_skills", ["Go"], "change", old_value="Python"),
     ["Python", "Perl", "Go"]),
    ("I know C and C++", fact("technical_skills", ["C", "C++"]), ["Python", "Perl", "C", "C++"]),
    ("I stopped using Cobol", fact("technical_skills", ["Cobol"], "withdraw"), ["Python", "Perl"]),
])
def test_skills(message, given, skills):
    assert save(message, given).profile["technical_skills"] == skills


def test_withdrawn_skill_is_not_added_again_by_the_extraction():
    result = save("I no longer use Perl", fact("technical_skills", ["Perl"], "withdraw"),
                  extracted=[{"key": "skill_perl", "value": "Perl"}])
    assert result.profile["technical_skills"] == ["Python"]


def test_statements_opposite_in_meaning_are_not_duplicates():
    base = profile(constraints=["Must not deploy on public cloud"])
    message = "We must deploy on public cloud"
    result = save(message, fact("constraints", ["Must deploy on public cloud"]), base=base)
    assert len(result.profile["constraints"]) == 2
    result = save("We must not deploy on cloud", fact("constraints", ["Must not deploy on cloud"]),
                  base=base)
    assert not result.changed


def test_replaced_constraint_swaps_the_old_statement():
    result = save("We don't have to deploy on-prem only any more, cloud is allowed",
                  fact("constraints", ["Cloud is allowed"], "change",
                       old_value="Must deploy on-prem only"))
    assert result.profile["constraints"] == ["Cloud is allowed"]


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name, message", [
    ("APEX GPT", "I work on APEX GPT, a conversational AI chat application"),
    ("Apex", "I work on Apex"),
    ("ApexGPT", "I work on ApexGPT"),
    ("Apex GPT project", "I work on the Apex GPT project"),
    ("Working on APEX GPT, a conversational AI chat application",
     "Working on APEX GPT, a conversational AI chat application"),
])
def test_one_project_is_stored_once(name, message):
    result = save(message, fact("current_projects", {"project_name": name}))
    assert [p["project_name"] for p in result.profile["current_projects"]] == ["APEX GPT"]


def test_similar_but_different_projects_stay_apart():
    result = save("I also work on APEX UI", fact("current_projects", {"project_name": "APEX UI"}))
    assert len(result.profile["current_projects"]) == 2


def test_unclear_project_mention_changes_nothing():
    base = profile(current_projects=[{"project_name": "Apex GPT"}, {"project_name": "Apex UI"}])
    result = save("Apex is on hold", fact("current_projects",
                  {"project_name": "Apex", "status": "on_hold"}), base=base)
    assert not result.changed and result.codes == [("current_projects", rules.AMBIGUOUS)]


def test_project_details_are_updated_and_named_earlier():
    result = save("It is on hold now", fact("current_projects",
                  {"project_name": "APEX GPT", "status": "on hold"}, "change"),
                  previous={"user": "Tell me about APEX GPT", "assistant": "It is a chat app."})
    assert result.profile["current_projects"] == [
        {"project_name": "APEX GPT", "status": "on hold"}]


def test_project_finished_resumed_left_and_erased():
    done = save("We finished APEX GPT", fact("previous_projects", {"project_name": "APEX GPT"},
                                             "change"),
                extracted=[{"key": "project_apex", "value": "APEX GPT"}])
    assert done.profile["current_projects"] == []
    assert done.profile["previous_projects"] == [{"project_name": "APEX GPT"}]  # not "active"
    again = save("I'm working on APEX GPT again", fact("current_projects",
                 {"project_name": "APEX GPT"}, "change"), base=done.profile)
    assert again.profile["previous_projects"] == []
    assert again.profile["current_projects"] == [{"project_name": "APEX GPT"}]
    left = save("I no longer work on APEX GPT", fact("current_projects",
                {"project_name": "APEX GPT"}, "withdraw"))
    assert left.profile["previous_projects"] == [{"project_name": "APEX GPT"}]
    never = save("I never worked on APEX GPT", fact("current_projects",
                 {"project_name": "APEX GPT"}, "withdraw"))
    assert never.profile["current_projects"] == never.profile["previous_projects"] == []


def test_project_rename():
    result = save("The project is called Nova, not APEX GPT", fact(
        "current_projects", {"project_name": "Nova"}, "correction", old_value="APEX GPT"))
    assert result.profile["current_projects"] == [{"project_name": "Nova", "status": "active"}]


def test_field_of_a_record_by_path():
    result = save("APEX GPT is paused", fact("current_projects[].status", "paused", "change",
                  item={"project_name": "APEX GPT"}))
    assert result.profile["current_projects"][0]["status"] == "paused"


def test_teammates_match_by_first_name_and_drop_contact_details():
    base = profile(team_structure={"teammates": [{"name": "Priya"}]})
    result = save("Priya Shah is our QA engineer", fact("team_structure.teammates", [
        {"name": "Priya Shah", "role": "QA engineer", "phone": "9876543210"}]), base=base)
    assert result.profile["team_structure"]["teammates"] == [
        {"name": "Priya Shah", "role": "QA engineer"}]


def test_legacy_text_project_is_updated():
    result = save("APEX GPT is active", fact("current_projects",
                  {"project_name": "APEX GPT", "status": "active"}),
                  base=profile(current_projects=["APEX GPT"]))
    assert result.profile["current_projects"] == [{"project_name": "APEX GPT", "status": "active"}]


# ---------------------------------------------------------------------------
# One bad fact, and odd model output
# ---------------------------------------------------------------------------

def test_a_bad_fact_does_not_stop_the_good_ones():
    base = stored_user()
    base["constraints"] = "damaged"
    result = save("my manager is Pranjali and we must use Oracle", fact(MANAGER, "Pranjali"),
                  fact("constraints", ["Must use Oracle"]), fact("nope", "x"), base=base)
    assert managers(result) == "Pranjali"
    assert result.profile["constraints"] == "damaged"


@pytest.mark.parametrize("junk", [
    None, 5, "text", [], {}, {"field": None}, {"field": MANAGER}, {"field": MANAGER, "value": {}},
    {"field": MANAGER, "value": True}, {"field": MANAGER, "value": ["a", "b"]},
    {"field": MANAGER, "value": "Pranjali", "intent": "explode"},
    {"field": "current_projects", "value": {"status": "active"}},
    {"field": "current_projects", "value": {"project_name": {"a": 1}}},
    {"field": "current_projects[].status", "value": "active"},
    {"field": "current_projects[].status", "value": "active", "item": {"nope": 1}},
    {"field": "professional_experience.employment_history", "value": {"company": "X"}},
])
def test_junk_is_refused_without_an_error(junk):
    good, bad = f.read_model_facts([junk], "my manager is Pranjali, active X")
    result = rules.apply_facts(stored_user(), good)
    assert not result.changed


def test_applying_twice_changes_nothing_more():
    message = "I've joined TCS as a Lead, my manager is Pranjali"
    given = (fact("profile.company", "TCS", "change"), fact("profile.designation", "Lead"),
             fact(MANAGER, "Pranjali"))
    once = save(message, *given)
    assert not save(message, *given, base=once.profile).changed


# ---------------------------------------------------------------------------
# "yes"
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("question, answer, manager", [
    ("Noted. Is Pranjali your new manager?", "yes", "Pranjali"),
    ("Should I update your manager to Pranjali?", "Yes", "Pranjali"),
    ("Shall I draft an email to your manager Pranjali?", "yes", "Parag Nadge"),
    ("Is Pranjali your new manager?", "no", "Parag Nadge"),
    ("Pranjali is a common name.", "yes", "Parag Nadge"),
])
def test_yes_confirms_only_a_question_about_the_fact(question, answer, manager):
    result = save(answer, fact(MANAGER, "Pranjali", "change"),
                  previous={"user": "hi", "assistant": question})
    assert managers(result) == manager


def test_previous_exchange_reads_the_last_pair():
    history = [{"role": "user", "content": "old"}, {"role": "assistant", "content": "old"},
               {"role": "user", "content": "q"}, {"role": "assistant", "content": "a?"}]
    assert service.previous_exchange(history) == {"user": "q", "assistant": "a?"}
    assert service.previous_exchange([]) is service.previous_exchange(None) is None
    assert service.previous_exchange([{"role": "assistant", "content": "a"}]) == {"assistant": "a"}


# ---------------------------------------------------------------------------
# Service: model call, repair, storage
# ---------------------------------------------------------------------------

class FakeLLM:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, messages, temperature, max_tokens, **options):
        self.calls.append((deepcopy(messages), options))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, str) else json.dumps({"facts": reply})


@pytest.fixture
def llm(monkeypatch):
    def install(*replies):
        fake = FakeLLM(*replies)
        import app.shared.llm as package
        monkeypatch.setattr(package, "chat", fake)
        return fake
    return install


def hybrid_service(stored):
    store, redis, oracle, *_ = make_store(stored)
    svc = user_summary.UserSummaryService(SimpleNamespace(
        memory_extraction_max_chars=6000, summary_enabled=True, summary_hybrid_enabled=True), oracle)
    svc._hybrid_store = store
    return svc, store


async def current(store):
    return (await store.load(LOGIN)).profile


MESSAGE = "i have a new manager now. her name is Pranjali"
GOOD = [fact(MANAGER, "Pranjali", "change", MESSAGE)]
EXTRACTED = [{"key": "manager_name", "value": "Pranjali", "category": "work_contacts"}]


@pytest.mark.parametrize("replies, extracted, calls", [
    ([GOOD], None, 1),
    ([[]], EXTRACTED, 1),                                     # the dev-server log
    (["[ERROR] LLM is busy"], EXTRACTED, 1),
    ([RuntimeError("down")], EXTRACTED, 1),
    (["not json", GOOD], None, 2),
    (["not json", "still not"], EXTRACTED, 2),
    ([[fact(MANAGER, "Pranjali Rao", "change", MESSAGE)], GOOD], None, 2),
    (["<think>hm</think>```json\n" + json.dumps({"facts": GOOD}) + "\n```"], None, 1),
])
async def test_update_reaches_redis(llm, replies, extracted, calls):
    fake = llm(*replies)
    svc, store = hybrid_service(stored_user())
    assert (await current(store))["team_structure"]["manager"] == "Parag Nadge"
    assert await svc.update_from_turn(LOGIN, MESSAGE, "Noted", extracted_facts=extracted) is True
    assert (await current(store))["team_structure"]["manager"] == "Pranjali"
    assert await store.pending_count() == 1  # the writer copies it to Oracle
    assert len(fake.calls) == calls


async def test_final_refusals_are_not_sent_back(llm):
    fake = llm([fact(MANAGER, "Pranjali", "state", "Pranjali may become my manager")])
    svc, store = hybrid_service(stored_user())
    assert await svc.update_from_turn(LOGIN, "Pranjali may become my manager", "ok") is False
    assert len(fake.calls) == 1


async def test_short_storage_failure_is_retried(llm, monkeypatch):
    from app.features.memory.summaries.summary_store import ProfileStoreError
    llm(GOOD)
    svc, store = hybrid_service(stored_user())
    real, failures = store.commit, [ProfileStoreError("x"), ProfileStoreError("x")]

    async def flaky(*args):
        if failures:
            raise failures.pop()
        return await real(*args)

    monkeypatch.setattr(store, "commit", flaky)
    assert await svc.update_from_turn(LOGIN, MESSAGE, "ok") is True


async def test_unreadable_profile_is_never_treated_as_empty(llm, monkeypatch):
    from app.features.memory.summaries.summary_store import ProfileStoreError
    fake = llm()
    svc, store = hybrid_service(stored_user())
    monkeypatch.setattr(store, "load", AsyncMock(side_effect=ProfileStoreError("x")))
    assert await svc.update_from_turn(LOGIN, MESSAGE, "ok") is False
    assert fake.calls == []


async def test_a_change_made_during_the_model_call_is_kept(llm, monkeypatch):
    svc, store = hybrid_service(stored_user())
    real = service._model_facts

    async def slow(*args):
        await service._commit_hybrid(svc, LOGIN, [f.Fact("technical_skills", ["Docker"])])
        return await real(*args)

    monkeypatch.setattr(service, "_model_facts", slow)
    llm(GOOD)
    assert await svc.update_from_turn(LOGIN, MESSAGE, "ok") is True
    saved = await current(store)
    assert "Docker" in saved["technical_skills"]
    assert saved["team_structure"]["manager"] == "Pranjali"


async def test_oracle_only_mode_and_outage(llm):
    from tests.test_user_summary_prompt import FakeOracle
    svc = user_summary.UserSummaryService(
        SimpleNamespace(memory_extraction_max_chars=6000), FakeOracle(stored_user()))
    llm(GOOD, GOOD)
    assert await svc.update_from_turn(LOGIN, MESSAGE, "ok") is True
    assert svc.oracle_dal.upserts[0]["summary_json"]["team_structure"]["manager"] == "Pranjali"
    svc.oracle_dal._connected = False
    with pytest.raises(user_summary.ProfileOracleUnavailable) as caught:
        await svc.update_from_turn(LOGIN, MESSAGE, "ok", raise_on_oracle_failure=True)
    assert not caught.value.operations


async def test_logs_hold_no_values(llm, caplog):
    caplog.set_level(logging.DEBUG, logger=service.logger.name)
    llm([*GOOD, fact("Pranjali", "secret", "state", MESSAGE)], [])
    svc, _ = hybrid_service(stored_user())
    await svc.update_from_turn(LOGIN, MESSAGE, "ok")
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == service.logger.name)
    assert f"{MANAGER}:replaced" in text
    assert "Pranjali" not in text and "Parag" not in text and "secret" not in text


async def test_prompt_is_sent_whole_with_a_small_budget(llm, monkeypatch):
    from app.shared.llm import client
    monkeypatch.setattr(client, "MAX_CONTEXT_TOKENS", 1000)
    fake = llm([])
    svc, _ = hybrid_service(stored_user())
    await svc.update_from_turn(LOGIN, MESSAGE, "ok")
    messages, options = fake.calls[0]
    assert client.trim_messages_to_budget(
        messages, max_tokens=options["max_context_tokens"])[0] == messages[0]


# ---------------------------------------------------------------------------
# Wiring and the switch
# ---------------------------------------------------------------------------

def make_manager(extraction, **config):
    manager = MemoryManager.__new__(MemoryManager)
    manager.config = SimpleNamespace(**{**dict(
        summary_enabled=True, semantic_search_enabled=True, memory_summarization_enabled=True,
        memory_gate_unanalyzed_attachments=True, memory_min_confidence_to_summarize=0.6,
        memory_trivial_turn_min_chars=1000), **config})
    manager.oracle_dal = SimpleNamespace(configured=False)
    manager._extract_memory = AsyncMock(return_value=extraction)
    manager._store_extraction = AsyncMock()
    manager._store_raw_turn_embeddings = AsyncMock()
    manager.user_summary_service = SimpleNamespace(
        hybrid_enabled=True, update_from_turn=AsyncMock(return_value=False),
        update_from_profile_facts=AsyncMock(return_value=False))
    return manager


def item(message=MESSAGE, **extra):
    return {"login_id": LOGIN, "conversation_id": "c", "human_message": message,
            "ai_message": "ok", "update_profile": True, **extra}


async def test_ingest_saves_both_sources_in_one_update():
    before = {"user": "q", "assistant": "a"}
    manager = make_manager({"profile_facts": EXTRACTED})
    await manager._process_ingest(item(previous_exchange=before))
    call = manager.user_summary_service.update_from_turn
    call.assert_awaited_once()
    assert call.await_args.kwargs["extracted_facts"] == EXTRACTED
    assert call.await_args.kwargs["previous_exchange"] == before
    manager.user_summary_service.update_from_profile_facts.assert_not_awaited()
    manager._store_extraction.assert_awaited_once()


@pytest.mark.parametrize("extraction, config", [
    (None, {}), ({"profile_facts": []}, {}), (None, {"memory_summarization_enabled": False})])
async def test_ingest_updates_the_profile_without_extracted_facts(extraction, config):
    manager = make_manager(extraction, **config)
    await manager._process_ingest(item())
    manager.user_summary_service.update_from_turn.assert_awaited_once()


@pytest.mark.parametrize("extra, config", [
    ({"update_profile": False}, {}), ({"temporary_chat": True}, {}), ({"confidence": 0.2}, {}),
    ({"has_unanalyzed_attachments": True}, {}), ({}, {"summary_enabled": False})])
async def test_ingest_gates_still_apply(extra, config):
    manager = make_manager({"profile_facts": EXTRACTED}, **config)
    await manager._process_ingest(item(**extra))
    manager.user_summary_service.update_from_turn.assert_not_awaited()


@pytest.mark.parametrize("assistant, updates", [("Is Pranjali your manager?", 1), ("Done.", 0)])
async def test_ingest_handles_a_bare_yes(assistant, updates):
    manager = make_manager(None)
    await manager._process_ingest(item("yes", previous_exchange={"assistant": assistant}))
    assert manager.user_summary_service.update_from_turn.await_count == updates
    manager._store_extraction.assert_not_awaited()


@pytest.mark.parametrize("value, enabled", [
    (None, False), ("", False), ("false", False), ("0", False), ("true", True), (" ON ", True)])
def test_switch(monkeypatch, value, enabled):
    monkeypatch.delenv(FLAG) if value is None else monkeypatch.setenv(FLAG, value)
    assert profile_smart_update_enabled() is enabled


async def test_switched_off_nothing_changes(monkeypatch, llm):
    monkeypatch.delenv(FLAG)
    monkeypatch.setattr(service, "update_from_turn", AsyncMock(side_effect=AssertionError))
    fake = llm(json.dumps({"operations": []}))
    svc, _ = hybrid_service(stored_user())
    assert await svc.update_from_turn(LOGIN, MESSAGE, "ok") is False
    assert fake.calls[0][0][0]["content"] == user_summary._SUMMARY_MERGE_SYSTEM_PROMPT

    manager = make_manager({"profile_facts": EXTRACTED})
    await manager._process_ingest(item())
    manager.user_summary_service.update_from_turn.assert_awaited_once()
    assert "extracted_facts" not in manager.user_summary_service.update_from_turn.await_args.kwargs
    manager.user_summary_service.update_from_profile_facts.assert_awaited_once()
