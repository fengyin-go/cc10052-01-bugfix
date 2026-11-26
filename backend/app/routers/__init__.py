"""业务路由汇总：领域专用路由先注册，通用资源路由兜底动态路径。"""
from __future__ import annotations

from fastapi import APIRouter

from app.routers import aa_check, resource, sample_ratio, variant_assign

ROUTERS = [aa_check, sample_ratio, variant_assign, resource]
