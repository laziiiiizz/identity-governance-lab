from pathlib import Path
from xml.etree import ElementTree as ET

RESOURCE = Path(__file__).parents[1] / "midpoint/resources/ad-ldap.xml"
NS = {
    "c": "http://midpoint.evolveum.com/xml/ns/public/common/common-3",
    "q": "http://prism.evolveum.com/xml/ns/public/query-3",
    "cap": "http://midpoint.evolveum.com/xml/ns/public/resource/capabilities-3",
}


def test_ad_links_existing_accounts_without_provisioning_users():
    resource = ET.parse(RESOURCE)
    assert resource.findtext(".//{*}connectionSecurity") == "ssl"
    assert resource.find(".//{*}bindPassword") is None
    for operation in ("create", "delete"):
        path = f"c:capabilities/c:configured/cap:{operation}/cap:enabled"
        assert resource.findtext(path, namespaces=NS) == "false"
    account = resource.find(".//c:objectType[c:kind='account']", NS)
    assert account.findtext("c:attribute/c:ref", namespaces=NS) == "ri:sAMAccountName"
    assert account.find("c:attribute/c:correlator", NS) is not None
    assert account.find("c:attribute/c:outbound", NS) is None
    assert account.find(".//c:addFocus", NS) is None
    assert account.find(".//c:reaction[c:situation='unlinked']/c:actions/c:link", NS) is not None


def test_only_payment_groups_follow_midpoint_role_links():
    resource = ET.parse(RESOURCE)
    types = resource.findall("c:schemaHandling/c:objectType", NS)
    group = next(t for t in types if t.findtext("c:kind", namespaces=NS) == "entitlement")
    scope = group.find("c:delineation", NS)
    base = scope.findtext("c:baseContext/c:filter/q:text", namespaces=NS)
    assert base == 'attributes/dn = "OU=Groups,OU=Corp,DC=corp,DC=lab"'
    assert scope.findtext("c:filter/q:text", namespaces=NS) == (
        'attributes/cn = "Payments-Initiate" or attributes/cn = "Payments-Approve"'
    )
    assert scope.findtext("c:baseContextClassificationUse", namespaces=NS) == "required"
    association = resource.find("c:schemaHandling/c:associationType", NS)
    assert association.findtext("c:object/c:objectType/c:intent", namespaces=NS) == "payment"
    assert group.findtext("c:intent", namespaces=NS) == "payment"
    mapping = association.find("c:subject/c:association", NS)
    assert mapping.findtext("c:sourceAttributeRef", namespaces=NS) == "ri:group"
    assert mapping.findtext("c:outbound//c:objectRef/c:ref", namespaces=NS) == "ri:group"
    assert mapping.find("c:outbound//c:associationFromLink", NS) is not None
    assert mapping.findtext("c:tolerant", namespaces=NS) == "false"
    assert mapping.find("c:inbound", NS) is None


def test_ad_tasks_touch_only_accounts_on_the_ad_resource():
    oid = ET.parse(RESOURCE).getroot().get("oid")
    tasks = RESOURCE.parents[1] / "tasks"
    for name, work in [
        ("import-ad-accounts.xml", "import"),
        ("reconcile-ad-accounts.xml", "reconciliation"),
    ]:
        objects = ET.parse(tasks / name).find(f"c:activity/c:work/c:{work}/c:resourceObjects", NS)
        assert objects.find("c:resourceRef", NS).get("oid") == oid, name
        assert objects.findtext("c:kind", namespaces=NS) == "account", name
        assert objects.findtext("c:intent", namespaces=NS) == "default", name
