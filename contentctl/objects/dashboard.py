import json
import pathlib
from enum import StrEnum
from typing import Any

from jinja2 import Environment
from pydantic import Field, field_validator, model_validator

from contentctl.objects.config import build
from contentctl.objects.enums import ContentStatus
from contentctl.objects.security_content_object import SecurityContentObject

import xml.etree.ElementTree as ET

DEFAULT_DASHBOARD_JINJA2_TEMPLATE = """{% if dashboard.version != 1 %}
<dashboard version="2" theme="{{ dashboard.theme }}">
    <label>{{ dashboard.name }}</label>
    <description></description>
    <definition><![CDATA[
{{ dashboard.pretty_print_json_obj() }}
    ]]></definition>
    <meta type="hiddenElements"><![CDATA[
{
	"hideEdit": false,
	"hideOpenInSearch": false,
	"hideExport": false
}
    ]]></meta>
</dashboard>
{% endif %}"""


class DashboardTheme(StrEnum):
    light = "light"
    dark = "dark"


class Dashboard(SecurityContentObject):
    j2_template: str = Field(
        default=DEFAULT_DASHBOARD_JINJA2_TEMPLATE,
        description="Jinja2 Template used to construct the dashboard",
    )
    description: str = Field(
        ...,
        description="A description of the dashboard. This does not have to match "
        "the description of the dashboard in the JSON file.",
        max_length=10000,
    )
    theme: DashboardTheme = Field(
        default=DashboardTheme.light,
        description="The theme of the dashboard. Choose between 'light' and 'dark'.",
    )
    json_obj: dict[str, Any] | None = Field(
        default=None, description="Valid JSON object that describes the dashboard"
    )
    xml_obj: str | None = Field(default=None, description="Valid XML object that describes the dashboard")
    status: ContentStatus = ContentStatus.production

    @field_validator("status", mode="after")
    @classmethod
    def NarrowStatus(cls, status: ContentStatus) -> ContentStatus:
        return cls.NarrowStatusTemplate(status, [ContentStatus.production])

    def label(self, config: build) -> str:
        return f"{config.app.label} - {self.name}"

    @classmethod
    def containing_folder(cls) -> pathlib.Path:
        return pathlib.Path("dashboards")

    @model_validator(mode="before")
    @classmethod
    def validate_fields_from_json(cls, data: Any) -> Any:
        yml_file_name: str | None = data.get("file_path", None)
        if yml_file_name is None:
            raise ValueError("File name not passed to dashboard constructor")
        yml_file_path = pathlib.Path(yml_file_name)
        json_file_path = yml_file_path.with_suffix(".json")
        xml_file_path = yml_file_path.with_suffix(".xml")
        
        if not json_file_path.is_file() and not xml_file_path.is_file():
            raise FileNotFoundError(
                f"Dashboard {yml_file_path} must be backed by either a JSON file ({json_file_path}) or an XML file ({xml_file_path}) on disk."
            )
        
        if json_file_path.is_file():
            with open(json_file_path, "r") as jsonFilePointer:
                try:
                    json_obj: dict[str, Any] = json.load(jsonFilePointer)
                except Exception as e:
                    raise ValueError(f"Unable to load data from {json_file_path}: {e!s}")

            name_from_file = data.get("name", None)
            name_from_json = json_obj.get("title", None)

            errors: list[str] = []
            if name_from_json is None:
                errors.append(f"'title' field is missing from {json_file_path}")
            elif name_from_json != name_from_file:
                errors.append(
                    f"The 'title' field in the JSON file [{json_file_path}] does not match the 'name' field in the YML object [{yml_file_path}]. These two MUST match:\n    "
                    f"title in JSON : {name_from_json}\n    "
                    f"title in YML  : {name_from_file}\n    "
                )

            description_from_json = json_obj.get("description", None)
            if description_from_json is None:
                errors.append("'description' field is missing from field 'json_object'")

            if len(errors) > 0:
                err_string = "\n  - ".join(errors)
                raise ValueError(f"Error(s) validating dashboard:\n  - {err_string}")

            data["name"] = name_from_file
            data["json_obj"] = json_obj
            data["xml_obj"] = None
            return data
        
        if xml_file_path.is_file():
            with open(xml_file_path, "r") as xmlFilePointer:
                try:
                    xml_obj: str = xmlFilePointer.read()
                    # Validate that it is well-formed XML
                    ET.fromstring(xml_obj)
                except Exception as e:
                    raise ValueError(f"Unable to load data from {xml_file_path}: {e!s}")
                data["xml_obj"] = xml_obj
                data["json_obj"] = None
                return data
            
        return data

    def pretty_print_json_obj(self):
        return json.dumps(self.json_obj, indent=4) if self.json_obj is not None else ""

    def getOutputFilepathRelativeToAppRoot(self, config: build) -> pathlib.Path:
        if self.file_path is None:
            raise FileNotFoundError(
                f"Dashboard {self.name} file_path was None. Dashboards must be backed by a file."
            )
        # Prefix with the appLabel__ in order to make a search for these easy with match="__"
        # in the default.xml file
        filename = f"{config.app.label}__{self.file_path.stem}.xml".lower().replace(
            " ", "_"
        )

        return pathlib.Path("default/data/ui/views") / filename

    def writeDashboardFile(self, j2_env: Environment, config: build):
        if self.version == 1 and self.xml_obj:
            dashboard_text = self.xml_obj
        elif self.xml_obj:
            dashboard_text = self.xml_obj
        else:
            template = j2_env.from_string(self.j2_template)
            dashboard_text = template.render(config=config, dashboard=self)

        with open(
                config.getPackageDirectoryPath()
                / self.getOutputFilepathRelativeToAppRoot(config),
                "a",
        ) as f:
            output_xml = dashboard_text.encode("utf-8", "ignore").decode("utf-8")
            f.write(output_xml)
