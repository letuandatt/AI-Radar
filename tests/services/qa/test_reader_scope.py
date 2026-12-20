"""Guard the last fresh read before evidence enters a prompt."""

import pytest

from app.models.read_scope import ReadScope
from app.services.qa.models import QANotFoundError
from app.services.retrieval.retrieval_models import RetrievalResponse
from tests.services.qa.test_context_assembler import article, assembler_for, ranked_item
from tests.services.qa.test_semantic_searcher import ANALYSIS
from tests.services.qa.test_semantic_searcher import search_stack as search_stack

SCOPE = ReadScope(frozenset({("rss", "publisher")}))


def test_context():
    visible = article(1)
    visible.source_url = "https://site.org/p?SECRET"
    private = article(2, "SECRET").model_copy(update={"source_type": "manual"})
    assembler, _ = assembler_for(visible, private)
    selected = [ranked_item(1), ranked_item(2)]
    pack = assembler.assemble(selected, question="q", scope=SCOPE)
    assert len(pack.blocks) == 1 and "SECRET" not in repr(pack)
    with pytest.raises(QANotFoundError):
        assembler.assemble(selected, question="q", scope=SCOPE, pinned_knowledge_id="id-2")


def test_scoped_related(search_stack):
    service, retrieval, browse, access = search_stack
    service._ranking.rank.return_value = []
    access.get_knowledge_item.return_value = article(1)
    retrieval.get_related_items.return_value = RetrievalResponse(query="q")
    service.search_ranked(ANALYSIS, context_knowledge_id="id-1", scope=SCOPE)
    assert len(browse.matching_ids.call_args_list) == 2
    assert all(call.kwargs["scope"] == SCOPE for call in browse.matching_ids.call_args_list)
    assert retrieval.get_related_items.call_args.kwargs["candidate_ids"] == {"a", "b"}
    assert retrieval.search.call_args.kwargs["candidate_ids"] == {"a", "b"}
