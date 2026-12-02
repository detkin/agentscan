"""A vault that is a plain local folder."""

import os

from vault.base import Vault


class PathVault(Vault):
    kind = "path"

    def __init__(self, url, config=None):
        Vault.__init__(self, os.path.expanduser(url), config)
        self.url = self.root

    def sync(self):
        os.makedirs(self.root, exist_ok=True)
