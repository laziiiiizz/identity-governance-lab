import xml.etree.ElementTree as ET
from pathlib import Path

C = "{http://midpoint.evolveum.com/xml/ns/public/common/common-3}"
MIDPOINT = Path(__file__).parent.parent / "midpoint"
DEFINITION = MIDPOINT / "certification" / "payments-roles-definition.xml"
CAMPAIGN = MIDPOINT / "certification" / "payments-roles-campaign.xml"
HR_RESOURCE = MIDPOINT / "resources" / "hr-csv.xml"
TEAM_ARCHETYPE = MIDPOINT / "archetypes" / "team.xml"
ADMINISTRATOR = "00000000-0000-0000-0000-000000000002"
REVIEWER_ROLE = "00000000-0000-0000-0000-00000000000b"
END_USER_ROLE = "00000000-0000-0000-0000-000000000008"


def root(path: Path) -> ET.Element:
    return ET.parse(path).getroot()


def canonical(element: ET.Element | None) -> str:
    assert element is not None
    return ET.canonicalize(ET.tostring(element), strip_text=True)


def reviewer_spec(path: Path) -> ET.Element:
    spec = root(path).find(f"{C}stageDefinition/{C}reviewerSpecification")
    assert spec is not None
    return spec


def test_campaign_reviews_the_same_items_as_its_definition():
    # The campaign is loaded raw, so midPoint never copies the scope from the definition
    assert canonical(root(CAMPAIGN).find(f"{C}scopeDefinition")) == canonical(
        root(DEFINITION).find(f"{C}scopeDefinition")
    )


def test_campaign_routes_reviews_like_its_definition():
    assert canonical(reviewer_spec(CAMPAIGN)) == canonical(reviewer_spec(DEFINITION))


def test_reviews_go_to_the_team_manager_and_never_to_the_holder():
    manager = reviewer_spec(DEFINITION).find(f"{C}useObjectManager")
    assert manager is not None
    assert manager.findtext(f"{C}orgType") == "team"
    assert manager.findtext(f"{C}allowSelf") == "false"


def test_administrator_reviews_only_when_no_manager_is_found():
    spec = reviewer_spec(DEFINITION)
    assert [r.get("oid") for r in spec.findall(f"{C}defaultReviewerRef")] == [ADMINISTRATOR]
    assert spec.find(f"{C}additionalReviewerRef") is None


def test_hr_feed_maps_the_manager_column():
    refs = [a.findtext(f"{C}ref") for a in root(HR_RESOURCE).iter(f"{C}attribute")]
    assert "ri:managerEmpNo" in refs


def test_team_orgs_get_their_grants_from_the_team_archetype():
    # Inducements copied into each org at creation would never pick up later changes
    populate = root(HR_RESOURCE).find(f".//{C}populateObject")
    assert populate is not None
    targets = [i.findtext(f"{C}target/{C}path") for i in populate.findall(f"{C}populateItem")]
    assert "inducement" not in targets
    assigned = [r.get("oid") for r in populate.iter(f"{C}targetRef")]
    assert assigned == [root(TEAM_ARCHETYPE).get("oid")]


def test_only_team_managers_get_reviewer_and_end_user_access():
    grants = {}
    for inducement in root(TEAM_ARCHETYPE).findall(f"{C}inducement"):
        relations = {o.findtext(f"{C}relation") for o in inducement.findall(f"{C}orderConstraint")}
        for target in inducement.findall(f"{C}targetRef"):
            grants[target.get("oid")] = relations
    both = {"org:manager", "org:default"}
    assert grants == {REVIEWER_ROLE: both, END_USER_ROLE: both}
