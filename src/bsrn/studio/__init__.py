"""Optional local interactive review interface."""
__version__ = "1.3.0"

from .app import create_app
from bsrn.review import ReviewSession

class Studio:
    def __init__(self, session):
        self.session = session

    @classmethod
    def from_dataset(cls, dataset, workspace, **kwargs):
        from bsrn.review.adapters import from_dataset
        return cls(from_dataset(dataset, workspace, **kwargs))

    def run(self, port=8765, open_browser=True):
        from .server import serve
        serve(self.session, port, open_browser)

__all__ = ['Studio', 'ReviewSession', 'create_app']
