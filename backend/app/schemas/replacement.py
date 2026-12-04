from pydantic import BaseModel, Field


class ReplacementOverrideUpdate(BaseModel):
    replacement_cost_override: float | None = Field(default=None, ge=0)
    useful_life_years: int | None = Field(default=None, ge=1, le=50)
    replacement_notes: str | None = None


class ReplacementRulesUpdate(BaseModel):
    max_repair_cost_ratio_pct: float = Field(..., ge=5, le=500)
    annual_repair_threshold_pct: float = Field(..., ge=5, le=500)
    max_unplanned_repairs: int = Field(..., ge=1, le=100)
    max_downtime_hours: float = Field(..., ge=1, le=10000)
    default_useful_life_years: int = Field(..., ge=1, le=30)
    inflation_rate_pct: float = Field(..., ge=0, le=50)
    high_cost_maintenance_alert_inr: float = Field(default=25000.0, ge=0)


class ReplacementRequisitionRequest(BaseModel):
    requisition_number: str | None = Field(default=None, max_length=80)
    remarks: str | None = Field(default=None, max_length=500)
