import unittest

from app.ops import AuthorizationRejected, OfficeMindSignClient, SimulatedNativeSystem
from app.ops.base import SecretInPayload
from tests.ops.support import Response, build


class SimulatedNativeSystemTests(unittest.TestCase):
    def setUp(self):
        self.support = build()
        self.sign = self.support["sign"]
        self.started = self.sign.begin(
            connector_id=self.support["connector"]["id"], system="Sage",
            operation="payments.send", payload_hash="abc123", employee_id="emp_finance")
        self.reference = self.sign.decide(self.started["request_id"],
                                          decided_by="Fiona Banda")["reference"]

    def test_sign_in_step_points_at_the_native_system(self):
        self.assertIn("request_id", self.started)
        self.assertEqual(self.started["interaction"]["mode"], "employee_sign_in")
        self.assertIn("Sage", self.started["interaction"]["url"])

    def test_authorization_binds_to_one_operation_and_payload(self):
        result = self.sign.verify(self.reference, operation="payments.send",
                                  payload_hash="abc123",
                                  connector_id=self.support["connector"]["id"])
        self.assertEqual(result["decision_source"], "native_system")
        self.assertEqual(result["decided_by"], "Fiona Banda")

    def test_changed_payload_is_rejected(self):
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(self.reference, operation="payments.send",
                             payload_hash="different")

    def test_other_operation_is_rejected(self):
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(self.reference, operation="payments.collect",
                             payload_hash="abc123")

    def test_other_system_is_rejected(self):
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(self.reference, operation="payments.send",
                             payload_hash="abc123", connector_id="conn_other")

    def test_authorization_is_single_use(self):
        self.sign.verify(self.reference, operation="payments.send", payload_hash="abc123")
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(self.reference, operation="payments.send", payload_hash="abc123")

    def test_expired_authorization_is_rejected(self):
        self.support["clock"].advance(minutes=11)
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(self.reference, operation="payments.send", payload_hash="abc123")

    def test_unknown_reference_is_rejected(self):
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify("nref_unknown", operation="payments.send", payload_hash="abc123")

    def test_native_refusal_leaves_no_reference(self):
        started = self.sign.begin(connector_id="c", system="Sage", operation="api.write",
                                  payload_hash="h", employee_id="e")
        answer = self.sign.decide(started["request_id"], approve=False)
        self.assertEqual(answer["reference"], "")
        with self.assertRaises(AuthorizationRejected):
            self.sign.verify(answer["reference"], operation="api.write", payload_hash="h")


class OfficeMindSignClientTests(unittest.TestCase):
    def test_client_opens_a_native_sign_in_step(self):
        sent = []

        def transport(call):
            sent.append(call)
            return Response(200, {"request_id": "req_1", "native_system": "Sage",
                                  "interaction": {"url": "https://sage.example/oauth",
                                                  "mode": "employee_sign_in"}})

        client = OfficeMindSignClient("https://sign.example", transport=transport)
        data = client.begin(connector_id="conn_1", system="Sage", operation="payments.send",
                            payload_hash="abc123", employee_id="emp_finance")
        self.assertEqual(data["request_id"], "req_1")
        body = sent[0]["body"]
        self.assertEqual(body["payload_hash"], "abc123")
        self.assertNotIn("payload", body)

    def test_client_sends_only_the_hash_and_operation(self):
        sent = []

        def transport(call):
            sent.append(call)
            return Response(200, {"authorized": True, "payload_hash": "abc123",
                                  "decision_source": "native_system",
                                  "native_system": "Sage", "decided_by": "Fiona Banda"})

        client = OfficeMindSignClient("https://sign.example", transport=transport)
        result = client.verify("nref_1", operation="payments.send", payload_hash="abc123",
                               connector_id="conn_1")
        self.assertEqual(result["decided_by"], "Fiona Banda")
        body = sent[0]["body"]
        self.assertEqual(body, {"reference": "nref_1", "connector_id": "conn_1",
                                "operation": "payments.send", "payload_hash": "abc123",
                                "employee_id": ""})
        self.assertNotIn("payload", body)

    def test_client_rejects_a_decision_that_is_not_native(self):
        client = OfficeMindSignClient(
            "https://sign.example",
            transport=lambda call: Response(200, {"authorized": True,
                                                  "decision_source": "officemind",
                                                  "payload_hash": "abc123"}))
        with self.assertRaises(AuthorizationRejected):
            client.verify("nref_1", operation="payments.send", payload_hash="abc123")

    def test_client_rejects_a_refusal(self):
        client = OfficeMindSignClient(
            "https://sign.example",
            transport=lambda call: Response(200, {"authorized": False, "reason": "Expired"}))
        with self.assertRaises(AuthorizationRejected):
            client.verify("nref_1", operation="payments.send", payload_hash="abc123")

    def test_client_never_sends_a_secret(self):
        client = OfficeMindSignClient(
            "https://sign.example",
            transport=lambda call: Response(200, {"authorized": True}))
        with self.assertRaises(SecretInPayload):
            client._post("/v1/gateway/requests", {"employee_id": "e", "token": "abc"})


if __name__ == "__main__":
    unittest.main()
