class LocalAppEntity:

    FIELD_ID = "id"
    FIELD_NAME = "name"
    FIELD_URL= "url"
    FIELD_VERSION="version"
    FIELD_SKIPPED_VERSION = "skipped_version"

    id: str
    name: str
    url: str
    version: str
    skipped_version: str

    def __init__(self, raw_obj: object):
        self.id = raw_obj[self.FIELD_ID]
        self.name = raw_obj[self.FIELD_NAME]
        self.url = raw_obj[self.FIELD_URL]
        self.version = raw_obj[self.FIELD_VERSION]
        self.skipped_version = raw_obj.get(self.FIELD_SKIPPED_VERSION) or ""

    def to_dict(self) -> dict:
        data = {self.FIELD_ID: self.id, self.FIELD_NAME: self.name, self.FIELD_URL:self.url,self.FIELD_VERSION:self.version}
        if self.skipped_version:
            data[self.FIELD_SKIPPED_VERSION] = self.skipped_version
        return data
