"""Helpers shared by several pages (cached so each runs once per dataset)."""

import pandas as pd
import streamlit as st

from src.ingestion.loader import DatasetMetadata
from src.profiling.profiler import DatasetProfile, profile_dataset
from src.profiling.quality_checks import QualityWarning, build_warnings
from src.profiling.quality_score import QualityScore, calculate_quality_score


def dataset_key(meta: DatasetMetadata) -> str:
    """Identifies one dataset version: file content + sheet + encoding."""
    return f"{meta.sha256}|{meta.sheet_name}|{meta.encoding}"


@st.cache_data(show_spinner="Profiling dataset...")
def analyse(cache_key: str, _df: pd.DataFrame) -> tuple[DatasetProfile, list[QualityWarning], QualityScore]:
    """Profile once per dataset version.

    The leading underscore in `_df` tells Streamlit not to hash the whole
    DataFrame; `cache_key` identifies it instead.
    """
    profile = profile_dataset(_df)
    return profile, build_warnings(_df, profile), calculate_quality_score(profile)
