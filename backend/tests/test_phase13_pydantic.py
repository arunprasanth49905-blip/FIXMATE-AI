"""Phase 13.7: Pydantic v1/v2 static analysis tests."""

from app.services.static_analysis_service import StaticAnalysisService


def test_pydantic_rules_positive_and_aliases() -> None:
    svc = StaticAnalysisService()

    src = (
        "from pydantic import BaseModel as BM, ConfigDict, Field as F, field_validator as fv\n"
        "class User(BM):\n"
        "    model_config = ConfigDict(extra='forbid')\n"
        "    class Config:\n"
        "        orm_mode = True\n"
        "    tags: list[str] = F(default_factory=[])\n"
        "    meta: dict = F(default={}, default_factory=dict)\n"
        "    @fv('tags')\n"
        "    def check_tags(self, v):\n"
        "        return v\n"
        "u = User(tags=['a'])\n"
        "raw = u.dict()\n"
    )
    findings, parse_failed = svc.analyze_file("Python", src)
    assert parse_failed is False
    rules = [f.rule_id for f in findings]
    assert "PYDANTIC001" in rules
    assert "PYDANTIC002" in rules
    assert "PYDANTIC003" in rules
    assert "PYDANTIC004" in rules
    assert "PYDANTIC005" in rules


def test_pydantic_v1_and_v2_valid_patterns_negative() -> None:
    svc = StaticAnalysisService()

    # Pure Pydantic v1 model using .dict() and class Config must NOT trigger PYDANTIC003 or PYDANTIC005
    v1_clean = (
        "from pydantic import BaseModel, Field\n"
        "class LegacyUser(BaseModel):\n"
        "    class Config:\n"
        "        orm_mode = True\n"
        "    tags: list[str] = Field(default_factory=list)\n"
        "u = LegacyUser()\n"
        "d = u.dict()\n"
    )
    f_v1, _ = svc.analyze_file("Python", v1_clean)
    assert [f for f in f_v1 if f.rule_id and f.rule_id.startswith("PYDANTIC")] == []

    # Valid Pydantic v2 model with @field_validator(cls, v) and @model_validator(mode='after')(self)
    v2_clean = (
        "from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator\n"
        "class ModernUser(BaseModel):\n"
        "    model_config = ConfigDict(extra='forbid')\n"
        "    tags: list[str] = Field(default_factory=list)\n"
        "    @field_validator('tags')\n"
        "    def check_tags(cls, v):\n"
        "        return v\n"
        "    @model_validator(mode='after')\n"
        "    def check_self(self):\n"
        "        return self\n"
        "u = ModernUser()\n"
        "d = u.model_dump()\n"
    )
    f_v2, _ = svc.analyze_file("Python", v2_clean)
    assert [f for f in f_v2 if f.rule_id and f.rule_id.startswith("PYDANTIC")] == []


def test_pydantic_mutable_defaults_copied_per_instance_and_non_pydantic_ignored() -> None:
    svc = StaticAnalysisService()

    # 1-3: Standard BaseModel mutable defaults are deep-copied per instance (no PYDANTIC001 bug)
    src_pyd = (
        "from pydantic import BaseModel\n"
        "class ItemModel(BaseModel):\n"
        "    items: list = []\n"
        "    config: dict = {}\n"
        "    extra: list = list()\n"
    )
    findings, parse_failed = svc.analyze_file("Python", src_pyd)
    assert parse_failed is False
    assert [f for f in findings if f.rule_id and f.rule_id.startswith("PYDANTIC")] == []

    # 4: Non-Pydantic class named BaseModel without pydantic import must not trigger PYDANTIC*
    src_plain = (
        "class BaseModel:\n"
        "    pass\n"
        "class Plain(BaseModel):\n"
        "    items: list = []\n"
    )
    f_plain, _ = svc.analyze_file("Python", src_plain)
    assert [f for f in f_plain if f.rule_id and f.rule_id.startswith("PYDANTIC")] == []
