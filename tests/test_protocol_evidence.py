import pytest
from app.protocols import nmap_protocol
from app.models import Service, AppSettings
from app.schemas import ServiceCreate, ServiceUpdate, ServiceOut

@pytest.mark.parametrize("name,tunnel,protocol", [
 ("http", None, "http"), ("http", "ssl", "https"),
 ("netbios-ssn", None, "smb"), ("microsoft-ds", None, "smb"),
 ("rpcbind", None, "rpcbind"), ("ms-sql-s", None, "mssql"),
 ("ms-wbt-server", None, "rdp"), ("imap", "ssl", "imaps"),
 ("rmiregistry", None, "java-rmi")])
def test_response_protocol(name,tunnel,protocol):
 assert nmap_protocol(dict(name=name,tunnel=tunnel,method="probed",conf="10")) == protocol

@pytest.mark.parametrize("evidence", [dict(name="tcpwrapped",method="probed"),dict(name="http",method="table"),dict(name="ssh",method="probed",conf="3")])
def test_unconfirmed_protocol(evidence):
 assert nmap_protocol(evidence) is None

def test_purpose_fields_absent():
 removed={"category","classification","kind_override"}
 assert not removed & set(Service.__table__.columns.keys())
 for schema in (ServiceCreate,ServiceUpdate,ServiceOut):
  assert not removed & schema.model_fields.keys()
 assert "show_category_filters" not in AppSettings.__table__.columns



def test_backup_detection_keeps_only_protocol_evidence():
    from pydantic import TypeAdapter
    from app.schemas import ProtocolDetection

    evidence = TypeAdapter(ProtocolDetection).validate_python({
        "confidence": "confirmed", "evidence": "HTTP response",
        "scanner": "nmap", "nmap": {"name": "http", "method": "probed"},
        "capabilities": ["browser"], "kind": "web", "category": "Network",
    })
    assert set(evidence) == {"confidence", "evidence", "scanner", "nmap"}
