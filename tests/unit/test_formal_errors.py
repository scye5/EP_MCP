

def test_oversized_reply_becomes_partial_with_resource_uri():
    """超过 24 KB 时，数据搬进资源，状态必须是 partial，警告要给出 URI。"""
    from ep_mcp.config import ServerConfig
    from ep_mcp.models import Record
    from ep_mcp.repositories.results import ResultStore
    from ep_mcp.tools.operations import Payload
    from ep_mcp.tools.registration import INLINE_BYTES, Publication
    from ep_mcp.tools.schemas import ToolReply

    class Blob(Record):
        text: str

    publication = Publication(
        config=ServerConfig(), store=ResultStore(), synthetic_ep=True
    )
    payload = Payload(Blob(text="x" * (INLINE_BYTES * 2)), status="ok")

    reply = publication.render(ToolReply[Blob], payload)
    body = reply.structuredContent

    assert body["status"] == "partial"
    assert body["result"] is None
    uri = body["details"]["uri"]
    assert any(uri in warning for warning in body["warnings"])
    assert len(reply.content[0].text.encode()) < INLINE_BYTES


def test_candidate_page_defaults_to_five():
    """默认页大小要小到不触发 24 KB 上限。"""
    from ep_mcp.tools.schemas import CandidateListInput

    assert CandidateListInput().limit == 5
