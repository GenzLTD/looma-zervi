"""对话记忆要落库，新进程还能读回域和关键选择。"""
from src.agents.navigator_memory import NavigatorMemory, reset_memory


class _MemoryDb:
    def __init__(self):
        self.rows = []

    def record_navigator_memory(self, user_id, memory_level, content, context=None,
                                domain=None, importance=1.0, session_id=None):
        self.rows.append({
            "id": len(self.rows) + 1,
            "user_id": user_id,
            "memory_level": memory_level,
            "content": content,
            "context": context,
            "domain": domain,
            "choice": content,
            "importance": importance,
            "session_id": session_id,
            "created_at": "2026-12-18 13:00:00",
            "referenced_count": 0,
        })

    def get_navigator_memories(self, user_id, memory_level=None, limit=20):
        rows = [r for r in self.rows if r["user_id"] == user_id]
        if memory_level:
            rows = [r for r in rows if r["memory_level"] == memory_level]
        return list(reversed(rows))[:limit]


def test_choice_is_reloaded_in_a_new_memory_object():
    db = _MemoryDb()
    first = NavigatorMemory(db=db)
    first.record_choice("user-1", "职业域", "先把实施经验补上", importance=3, session_id="s1")
    assert any(r["memory_level"] == "deep" and r["domain"] == "职业域" for r in db.rows)

    second = NavigatorMemory(db=db)
    stats = second.get_memory_stats("user-1")
    assert stats["deep_count"] >= 1
    assert stats["recent"][0]["domain"] == "职业域"
    assert "实施经验" in stats["recent"][0]["choice"]
    same = [row for row in stats["recent"] if "实施经验" in row["choice"]]
    assert len(same) == 1
    assert same[0]["level"] == "deep"
    reset_memory()
