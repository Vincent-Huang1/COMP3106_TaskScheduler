from dataclasses import dataclass

@dataclass(frozen=True)
class Task:
    id: int
    duration: int
    deadline: int
    priority: int
    category: str
    preference: str
