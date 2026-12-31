"""Only simulated tool declarations and in-memory JSON-RPC responses."""

from contextlib import nullcontext
import unittest
from unittest.mock import patch

import supply_mcp as mcp
import supply_oauth as api


class DeclarationTests(unittest.TestCase):
    def setUp(self):
        self.marker = "fixture-untrusted-payload"
        self.arg = "product_code"
        self.schema = dict(type="object", required=[self.arg], properties={self.arg: {"type": "string"}})
        self.spec = dict(name=mcp.DETAIL, inputSchema=self.schema,
                         annotations=dict(readOnlyHint=True, destructiveHint=False),
                         description=self.marker)

    def reject(self, reason, limit=None):
        with self.assertRaises(mcp.Rejected) as error:
            mcp.check_tool(self.spec, limit)
        self.assertEqual(str(error.exception), reason)
        self.assertIsNone(error.exception.__context__)

    def test_schema_not_mapping(self):
        self.spec["inputSchema"] = self.marker
        self.reject("schema_type_mismatch")

    def test_non_object_schema(self):
        self.schema["type"] = self.marker
        self.reject("schema_type_mismatch")

    def test_missing_target(self):
        self.schema["required"] = [self.marker]
        self.reject("required_missing_target")

    def test_required_not_array(self):
        self.schema["required"] = self.arg
        self.reject("required_missing_target")

    def test_duplicate_required(self):
        self.schema["required"].append(self.arg)
        self.reject("required_extra_fields")

    def test_extra_required(self):
        self.schema["required"].insert(0, self.marker)
        self.reject("required_extra_fields")

    def test_missing_target_property(self):
        self.schema["properties"] = {self.marker: {}}
        self.reject("arg_type_mismatch")

    def test_wrong_target_type(self):
        self.schema["properties"][self.arg]["type"] = self.marker
        self.reject("arg_type_mismatch")

    def test_bad_array_element(self):
        self.spec["name"] = mcp.BATCH
        self.schema.update(required=["product_codes"], properties={"product_codes": dict(type="array", items=None)})
        self.reject("arg_type_mismatch")

    def test_non_numeric_limit(self):
        self.spec["name"] = mcp.ALTS
        self.schema["properties"]["limit"] = {"type": "string"}
        self.reject("arg_type_mismatch", 2)

    def test_no_permission(self):
        self.spec.pop("annotations")
        self.reject("permission_mismatch")

    def test_unknown_readonly(self):
        self.spec["annotations"]["readOnlyHint"] = 1
        self.reject("permission_mismatch")

    def test_unknown_destructive(self):
        self.spec["annotations"]["destructiveHint"] = None
        self.reject("permission_mismatch")

    def test_descriptions_cannot_override_permissions(self):
        self.spec["title"] = "read-only"
        self.spec["annotations"]["destructiveHint"] = True
        self.reject("permission_mismatch")

    def test_metadata_does_not_become_arguments(self):
        self.schema["properties"]["optional"] = {"type": "string"}
        self.spec["title"] = self.marker
        self.assertIsNone(mcp.check_tool(self.spec, None))

    def test_simulated_list_stops_before_call(self):
        methods = []

        def exchange(path, msg, *, headers):
            methods.append(msg["method"])
            result = dict(protocolVersion=api._VERSION) if msg["method"] == "initialize" else dict(tools=[self.spec])
            return dict(jsonrpc="2.0", result=result, id=msg.get("id")), None

        with patch.object(api.os, "startfile", create=True) as browser, \
                patch.object(api, "_authorize", return_value=nullcontext(self.marker)), \
                patch.object(api, "_exchange", side_effect=exchange):
            for reason, bad in (
                    ("schema_type_mismatch", dict(type="array")),
                    ("required_missing_target", dict(required=[self.marker])),
                    ("required_extra_fields", dict(required=[self.arg, self.marker])),
                    ("arg_type_mismatch", dict(properties={self.arg: self.marker}))):
                methods.clear()
                with patch.dict(self.schema, bad), self.assertRaises(ValueError) as error:
                    api.lookup("C00011", 1)
                self.assertIn(reason, str(error.exception))
                self.assertNotIn(self.marker, str(error.exception))
                self.assertEqual(methods, ["initialize", "notifications/initialized", "tools/list"])
            browser.assert_not_called()
