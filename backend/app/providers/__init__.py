from functools import lru_cache

from ..config import get_settings
from .base import JobProvider


@lru_cache
def get_job_provider() -> JobProvider:
    # cached process-wide; tests that change settings call get_job_provider.cache_clear()
    provider = get_settings().job_provider.lower()
    if provider == "snapshot":
        from .snapshot import SnapshotJobProvider
        return SnapshotJobProvider()
    if provider == "adzuna":
        from .adzuna import AdzunaJobProvider
        return AdzunaJobProvider()
    if provider == "jobspy":
        from .jobspy_provider import JobSpyProvider
        return JobSpyProvider()
    from .sample import SampleJobProvider
    return SampleJobProvider()
