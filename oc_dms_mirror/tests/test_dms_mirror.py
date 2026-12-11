#!/usr/bin/env python3

import os
import tempfile
import json

import unittest
import unittest.mock
from unittest.mock import Mock, call
import requests.exceptions
from ..dms_mirror import DmsMirror, DMS_UNAVAILABLE, EventSkipped
from oc_cdtapi.DmsAPI import DmsAPIv3
from oc_cdtapi.API import HttpAPIError
from string import Template
import re
from oc_checksumsq.checksums_interface import FileLocation

# disable extra logging
import logging
logging.getLogger().propagate = False
logging.getLogger().disabled = True

class DmsMirrorTestBase(unittest.TestCase):
    def setUp(self):
        self.env = {
                'AMQP_URL': 'amqp://amqp.example.com:5672',
                'AMQP_USER': 'test_amqp_user',
                'AMQP_PASSWORD': 'test_amqp_password',
                'MVN_URL': 'https://mvn.example.com/nexus',
                'MVN_USER': 'test_mvn_user',
                'MVN_PASSWORD': 'test_mvn_password',
                'MVN_UPLOAD_REPO': 'test_upload_repo',
                'MVN_DOWNLOAD_REPO': 'test_download_repo',
                'MVN_PREFIX': 'com.example',
                'DMS_URL': 'https://dms.example.com',
                'DMS_USER': 'test_dms_user',
                'DMS_PASSWORD': 'test_dms_password',
                'PSQL_MQ_URL': 'https://psql.example.com',
                'PSQL_MQ_USER': 'test_psql_mq_user',
                'PSQL_MQ_PASSWORD': 'test_psql_mq_password',
        }

        self.gav_template = {
            "ci_type": "$component",
            "tgtGavTemplate": {
                "notes": "$prefix.ext.release_notes:$component\\$c_hyphen:\\$v:\\$p",
                "distribution": "$prefix.$client.$component:\\$n\\$c_hyphen:\\$v:\\$p",
                "report": "$prefix.ext.release_notes:$component\\$c_hyphen:\\$v:\\$p",
                "documentation": "$prefix.ext.documentation:$component\\$c_hyphen:\\$v:\\$p"
            }
        }


        self.args = unittest.mock.MagicMock()
        self.args.amqp_url = self.env.get('AMQP_URL')
        self.args.amqp_username = self.env.get('AMQP_USER')
        self.args.amqp_password = self.env.get('AMQP_PASSWORD')
        self.args.config_file = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'resources', 'config.json')
        self.args.gav_template_config_file = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'resources', 'config.json')
        self.args.mvn_prefix = self.env.get('MVN_PREFIX')
        self.args.mvn_url = self.env.get('MVN_URL')
        self.args.mvn_user = self.env.get('MVN_USER')
        self.args.mvn_password = self.env.get('MVN_PASSWORD')
        self.args.mvn_upload_repo = self.env.get('MVN_UPLOAD_REPO')
        self.args.mvn_download_repo = self.env.get('MVN_DOWNLOAD_REPO')
        self.args.dms_url = self.env.get('DMS_URL')
        self.args.dms_user = self.env.get('DMS_USER')
        self.args.dms_password = self.env.get('DMS_PASSWORD')
        self.args.psql_mq_url = self.env.get('PSQL_MQ_URL')
        self.args.psql_mq_user = self.env.get('PSQL_MQ_USER')
        self.args.psql_mq_password = self.env.get('PSQL_MQ_PASSWORD')
        self.args.msg_target = 'amqp'
        self.args.ci_type_documentation = 'DOCS'
        self.args.ci_type_release_notes = 'RELEASENOTES'
        self.args.always_enqueue = False
        self.args.versions_limit = 3
        self.args.ci_type_group_solution = 'client-solution'
        self.dmsmirror = DmsMirror()
        self.dmsmirror._queue_client = unittest.mock.MagicMock()
        self.dmsmirror._psql_mq_client = unittest.mock.MagicMock()
        self.dmsmirror._mvn_client = unittest.mock.MagicMock()
        self.dmsmirror._gav_template = self.gav_template


class DmsMirrorInitTestSuite(DmsMirrorTestBase):
    def test_init(self):

        with unittest.mock.patch.dict(os.environ, self.env):
            _parser = self.dmsmirror.basic_args()

        _supposed_defaults = {
                'amqp_url': self.env.get('AMQP_URL'),
                'queue': '\x63dt.dlartifa\x63ts.input',
                'declare': 'no',
                'amqp_username': self.env.get('AMQP_USER'),
                'amqp_password': self.env.get('AMQP_PASSWORD'),
                'reconnect_tries': 0,
                'reconnect_delay': 0,
                'priority': 1,
                'queue_cnt': '\x63dt.dl\x63ontents.input',
                'log_level': 20,
                'config_file': os.path.join(os.getcwd(), 'config.json'),
                'retries_count': 5,
                'versions_limit': 3,
                'mvn_prefix': self.env.get('MVN_PREFIX'),
                'mvn_url': self.env.get('MVN_URL'),
                'mvn_user': self.env.get('MVN_USER'),
                'mvn_password': self.env.get('MVN_PASSWORD'),
                'mvn_upload_repo': self.env.get('MVN_UPLOAD_REPO'),
                'mvn_download_repo': self.env.get('MVN_DOWNLOAD_REPO'),
                'dms_url': self.env.get('DMS_URL'),
                'dms_user': self.env.get('DMS_USER'),
                'dms_password': self.env.get('DMS_PASSWORD'),
                'ci_type_release_notes': 'RELEASENOTES',
                'ci_type_documentation': 'DOCS',
                'ci_type_group_solution': 'client-solution'}

        for _k, _v in _supposed_defaults.items():
            self.assertEqual(_parser.get_default(_k), _v)

class DmsMirrorTestSuite(DmsMirrorTestBase):
    def setUp(self):
        super().setUp()
        self.dmsmirror._dms_client = DmsAPIv3(
                root=self.args.dms_url,
                user=self.args.dms_user,
                auth=self.args.dms_password)
        self.dmsmirror.setup_from_args(self.args)

        with open(self.args.config_file, mode='rt') as _config:
            self.dmsmirror._components_config = json.load(_config)

        # components as DMS returns them, keyed by ID
        self.dmsmirror._components = {
                _component: {"id": _component, "labels": []} for _component in self.dmsmirror._components_config}

    def test_always_enqueue(self):
        artifact_info = {'type': 'notes'}
        self.dmsmirror._register_artifact = unittest.mock.MagicMock()
        self.dmsmirror._mvn_client.exists = unittest.mock.MagicMock(return_value=True)
        self.dmsmirror._make_gav_substitute = unittest.mock.MagicMock(return_value={
            "prefix": "com.example",
            "v": "0.0.0.0",
            "p": "bin",
            "c_hyphen": ""})
        self.dmsmirror._args.always_enqueue = True
        self.dmsmirror.process_artifact(artifact_info,'component','c')
        self.dmsmirror._register_artifact.assert_called_once_with(
            'com.example.release_notes:component:0.0.0.0:bin', 'RELEASENOTES')
        self.dmsmirror._make_gav_substitute.assert_called_once_with(
            'component', 'c', artifact_info)
        self.dmsmirror._mvn_client.exists.assert_called_once_with(
            'com.example.release_notes:component:0.0.0.0:bin',
            repo=self.args.mvn_download_repo)

    def test_process_component_ok(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        _versions = ["1", "2", "3"]
        self.assertIsNotNone(_component)
        self.dmsmirror.process_version = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror._dms_client.get_versions = unittest.mock.MagicMock(return_value=_versions)
        self.dmsmirror._dms_client.get_versions.__name__ = "get_versions"
        self.assertIsNone(self.dmsmirror.process_component(_component))
        self.assertEqual(self.dmsmirror.process_version.call_count, len(_versions))
        self.dmsmirror._dms_client.get_versions.assert_called_once_with(_component)

        for _version in _versions:
            self.dmsmirror.process_version.assert_any_call(_version, _component)

    def test_process_component__versions_limit(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        # DMS returns the newest released versions first
        _versions = ["2.0", "1.10", "1.9", "1.2", "0.5"]
        self.dmsmirror.process_version = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror._dms_client.get_versions = unittest.mock.MagicMock(return_value=_versions)
        self.dmsmirror._dms_client.get_versions.__name__ = "get_versions"
        self.assertIsNone(self.dmsmirror.process_component(_component))
        self.assertEqual(self.dmsmirror.process_version.call_args_list, [
            call("2.0", _component), call("1.10", _component), call("1.9", _component)])

    def test_load_components__keyed_by_id(self):
        self.dmsmirror._dms_client.get_components = unittest.mock.MagicMock(
            return_value=[{"id": "legacy-comp", "labels": []}, {"id": "new-comp", "labels": []}])
        self.dmsmirror._dms_client.get_components.__name__ = "get_components"
        self.dmsmirror.load_components()
        self.assertEqual(list(self.dmsmirror._components), ["legacy-comp", "new-comp"])
        self.assertEqual(self.dmsmirror._components["new-comp"], {"id": "new-comp", "labels": []})

    def test_warn_unknown_config_components(self):
        self.dmsmirror._components = {"legacy-comp": {"id": "legacy-comp"}}
        self.dmsmirror._components_config = {"legacy-comp": {}, "archived-comp": {}}
        self.dmsmirror.logger = unittest.mock.MagicMock()
        self.dmsmirror.warn_unknown_config_components()
        self.dmsmirror.logger.warning.assert_called_once()
        self.assertIn("[archived-comp]", self.dmsmirror.logger.warning.call_args[0][0])

    def test_process_component__test_component(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        _versions = ["1", "2", "3"]
        self.assertIsNotNone(_component)
        self.dmsmirror._components[_component]["labels"] = ["test-component"]
        self.dmsmirror.process_version = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror._dms_client.get_versions = unittest.mock.MagicMock(return_value=_versions)
        self.dmsmirror._dms_client.get_versions.__name__ = "get_versions"
        self.assertIsNone(self.dmsmirror.process_component(_component))
        self.dmsmirror._dms_client.get_versions.assert_not_called()
        self.dmsmirror.process_version.assert_not_called()

    def test_process_component__exception(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        self.assertIsNotNone(_component)
        _exc = Exception("test")
        self.dmsmirror.process_version = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror._dms_client.get_versions = unittest.mock.MagicMock(side_effect=_exc)
        self.dmsmirror._dms_client.get_versions.__name__ = "get_versions"
        self.assertIsInstance(self.dmsmirror.process_component(_component), str)
        self.dmsmirror.process_version.assert_not_called()
        self.dmsmirror._dms_client.get_versions.assert_called_once_with(_component)

    def test_process_version(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        self.assertIsNotNone(_component)
        _artifacts = ["a1", "a2", "a3"]
        _version = "1"
        self.dmsmirror.process_artifact = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror._dms_client.get_artifacts = unittest.mock.MagicMock(return_value=_artifacts)
        self.dmsmirror._dms_client.get_artifacts.__name__ = "get_artifacts"
        self.assertIsNone(self.dmsmirror.process_version(_version, _component))
        self.assertEqual(self.dmsmirror.process_artifact.call_count, len(_artifacts))
        self.dmsmirror._dms_client.get_artifacts.assert_called_once_with(_component, _version)

        for _artifact in _artifacts:
            self.dmsmirror.process_artifact.assert_any_call(_artifact, _component, _version)

    def _get_artifact_test_case(self, suffix):
        _config = self.dmsmirror._components_config

        for _component, _params in _config.items():
            if any(list(map(lambda _x: not _params.get(_x), ["tgtGavTemplate", "ci_type"]))):
                continue

            for _artifact_type, _tgtGavTemplate in _params.get("tgtGavTemplate").items():
                if suffix in _tgtGavTemplate:
                    return (_component,
                            self.dmsmirror._get_static_ci_type(_artifact_type) or _params["ci_type"],
                            _artifact_type)

    def _process_artifact_asserts(self, component, version, artifact, artifact_type,
                                  ci_type, substitutes, artifact_info=dict()):
        _tgt_gav = self.dmsmirror._components_config[component]["tgtGavTemplate"][artifact_type].replace("\\", "")
        _tgt_gav = Template(_tgt_gav).substitute(substitutes)
        _tgt_gav = re.sub('[^\w\-\.\:_]+', "_", _tgt_gav)

        # target artifacts does not exist
        self.dmsmirror._mvn_client.exists = unittest.mock.MagicMock(return_value=False)
        self.dmsmirror._copy_artifact = unittest.mock.MagicMock(return_value=True)
        self.dmsmirror._register_artifact = unittest.mock.MagicMock(return_value=None)

        self.dmsmirror._dms_client.get_artifact_info = unittest.mock.MagicMock(return_value=artifact_info)

        self.assertIsNone(self.dmsmirror.process_artifact(artifact, component, version))
        self.dmsmirror._mvn_client.exists.assert_called_once_with(_tgt_gav, repo=self.args.mvn_download_repo)
        self.dmsmirror._register_artifact.assert_called_once_with(_tgt_gav, ci_type)
        self.dmsmirror._copy_artifact.assert_called_once_with(component, version, artifact, _tgt_gav)

        self.dmsmirror._dms_client.get_artifact_info.assert_called_once_with(component, version, artifact["id"])

        # now case when target artifact exists
        self.dmsmirror._mvn_client.exists.reset_mock()
        self.dmsmirror._mvn_client.exists.return_value = True
        self.dmsmirror._copy_artifact.reset_mock()
        self.dmsmirror._register_artifact.reset_mock()

        self.dmsmirror._dms_client.get_artifact_info.reset_mock()

        self.assertIsNone(self.dmsmirror.process_artifact(artifact, component, version))
        self.dmsmirror._mvn_client.exists.assert_called_once_with(_tgt_gav, repo=self.args.mvn_download_repo)
        self.dmsmirror._register_artifact.assert_not_called()
        self.dmsmirror._copy_artifact.assert_not_called()

        self.dmsmirror._dms_client.get_artifact_info.assert_called_once_with(component, version, artifact["id"])

    def test_register_artifact_amqp(self):
        self.args.msg_target = 'amqp'
        _tgt_gav = f"{self.args.mvn_prefix}.target:artifact:1:pkg"
        _ci_type = "CITYPE"

        mock_message = ["register_file", [[_tgt_gav, "NXS", None], _ci_type, 0], {}]
        self.dmsmirror._psql_mq_client.compose_message.return_value = mock_message

        self.dmsmirror._register_artifact(_tgt_gav, _ci_type)

        self.dmsmirror._queue_client.connect.assert_called_once()
        self.dmsmirror._queue_client.register_file.assert_called_once_with(
                FileLocation(_tgt_gav, "NXS", None), _ci_type, 0)
        self.dmsmirror._queue_client.disconnect.assert_called_once()

        mock_params = {
            "location": FileLocation(_tgt_gav, "NXS", None),
            "citype": _ci_type,
            "depth": 0
        }
    
    def test_register_artifact_db(self):
        _tgt_gav = f"{self.args.mvn_prefix}.target:artifact:1:pkg"
        _ci_type = "CITYPE"
        self.args.msg_target='db'
        mock_message = ["register_file", [[_tgt_gav, "NXS", None], _ci_type, 0], {}]
        self.dmsmirror._psql_mq_client.compose_message.return_value = mock_message

        self.dmsmirror._register_artifact(_tgt_gav, _ci_type)

        mock_params = {
            "location": FileLocation(_tgt_gav, "NXS", None),
            "citype": _ci_type,
            "depth": 0
        }
        self.dmsmirror._psql_mq_client.compose_message.assert_called_once_with("register_file", mock_params)
        self.dmsmirror._psql_mq_client.enqueue_message.assert_called_once_with("cdt.dlartifacts.input", mock_message)

    def test_get_static_ci_type(self):
        self.assertEqual(self.dmsmirror._get_static_ci_type("documentation"), self.args.ci_type_documentation)
        self.assertEqual(self.dmsmirror._get_static_ci_type("notes"), self.args.ci_type_release_notes)
        self.assertEqual(self.dmsmirror._get_static_ci_type("report"), self.args.ci_type_release_notes)
        self.assertIsNone(self.dmsmirror._get_static_ci_type("distribution"))

    def test_process_artifact__no_template_for_type(self):
        _component = list(self.dmsmirror._components_config.keys()).pop()
        self.dmsmirror._make_gav_substitute = unittest.mock.MagicMock()
        self.dmsmirror._copy_artifact = unittest.mock.MagicMock()
        self.dmsmirror._register_artifact = unittest.mock.MagicMock()
        self.assertIsNone(self.dmsmirror.process_artifact({"type": "unknown-type", "id": 1}, _component, "1"))
        self.dmsmirror._make_gav_substitute.assert_not_called()
        self.dmsmirror._copy_artifact.assert_not_called()
        self.dmsmirror._register_artifact.assert_not_called()

    def _process_artifact_with_download_error(self, error):
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_colon")
        self.args.retries_count = 2
        self.dmsmirror._make_gav_substitute = unittest.mock.MagicMock(return_value={
            "prefix": "com.example", "n": "n", "v": "1", "p": "zip", "c_colon": "", "cl": "", "c_hyphen": "", "at": "x"})
        self.dmsmirror._mvn_client.exists = unittest.mock.MagicMock(return_value=False)
        self.dmsmirror._mvn_client.upload = unittest.mock.MagicMock()
        self.dmsmirror._dms_client.download_component = unittest.mock.MagicMock(side_effect=error)
        self.dmsmirror._dms_client.download_component.__name__ = "download_component"
        self.dmsmirror._register_artifact = unittest.mock.MagicMock()
        self.dmsmirror.logger = unittest.mock.MagicMock()
        with unittest.mock.patch("oc_dms_mirror.dms_mirror.time.sleep"):
            return self.dmsmirror.process_artifact({"type": _artifact_type, "id": 1}, _component, "1")

    def test_process_artifact__missing_in_dms_storage(self):
        _missing = Mock(json=Mock(return_value={
            "code": "DMS-40006",
            "detail": "org.octopusden.octopus.dms.exception.UnableToFindArtifactException",
            "message": "Artifact 'com/example/distribution-1.tgz' was not found in any of the repositories"}))
        self.assertIsNone(self._process_artifact_with_download_error(HttpAPIError(code=400, resp=_missing)))
        self.dmsmirror._register_artifact.assert_not_called()
        self.assertIn("was not found in any of the repositories", self.dmsmirror.logger.warning.call_args[0][0])

        self.assertIsNone(self._process_artifact_with_download_error(HttpAPIError(code=404, resp=Mock(json=Mock(side_effect=ValueError)))))
        self.dmsmirror._register_artifact.assert_not_called()

        # matched by the exception class too, in case only the error code changes
        _missing = Mock(json=Mock(return_value={
            "code": "DMS-49999", "detail": "org.octopusden.octopus.dms.exception.UnableToFindArtifactException"}))
        self.assertIsNone(self._process_artifact_with_download_error(HttpAPIError(code=400, resp=_missing)))
        self.dmsmirror._register_artifact.assert_not_called()

    def test_process_artifact__dms_server_error_on_download(self):
        for _code in [500, 502, 503]:
            self.assertIsNone(self._process_artifact_with_download_error(HttpAPIError(code=_code, resp=None)))
            # retried before giving up, then skipped
            self.assertEqual(self.dmsmirror._dms_client.download_component.call_count, 2)
            self.dmsmirror._mvn_client.upload.assert_not_called()
            self.dmsmirror._register_artifact.assert_not_called()
            self.assertIn(f"DMS failed to download", self.dmsmirror.logger.warning.call_args[0][0])
            self.assertIn(f"with [{_code}]", self.dmsmirror.logger.warning.call_args[0][0])

    def test_process_artifact__other_download_error_fails(self):
        for _error in [HttpAPIError(code=400, resp=Mock(json=Mock(return_value={"code": "DMS-40000"}))),
                       HttpAPIError(code=401, resp=Mock(json=Mock(side_effect=ValueError)))]:
            with self.assertRaises(HttpAPIError):
                self._process_artifact_with_download_error(_error)

            self.dmsmirror._register_artifact.assert_not_called()

    def test_process_artifact__nexus_error_still_fails(self):
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_colon")
        self.dmsmirror._make_gav_substitute = unittest.mock.MagicMock(return_value={
            "prefix": "com.example", "n": "n", "v": "1", "p": "zip", "c_colon": "", "cl": "", "c_hyphen": "", "at": "x"})
        self.dmsmirror._mvn_client.exists = unittest.mock.MagicMock(return_value=False)
        self.dmsmirror._mvn_client.upload = unittest.mock.MagicMock(side_effect=HttpAPIError(code=500))
        self.dmsmirror._dms_client.download_component = unittest.mock.MagicMock()
        self.dmsmirror._dms_client.download_component.__name__ = "download_component"
        self.dmsmirror._register_artifact = unittest.mock.MagicMock()
        with self.assertRaises(HttpAPIError):
            self.dmsmirror.process_artifact({"type": _artifact_type, "id": 1}, _component, "1")
        self.dmsmirror._register_artifact.assert_not_called()

    def test_process_artifact__dms_server_error_on_artifact_info(self):
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_colon")
        self.args.retries_count = 1
        self.dmsmirror._dms_client.get_artifact_info = unittest.mock.MagicMock(side_effect=HttpAPIError(code=500))
        self.dmsmirror._dms_client.get_artifact_info.__name__ = "get_artifact_info"
        self.dmsmirror._mvn_client.exists = unittest.mock.MagicMock()
        self.dmsmirror._copy_artifact = unittest.mock.MagicMock()
        self.dmsmirror.logger = unittest.mock.MagicMock()
        self.assertIsNone(self.dmsmirror.process_artifact({"type": _artifact_type, "id": 1, "fileName": "a-1.zip"}, _component, "1"))
        self.dmsmirror._mvn_client.exists.assert_not_called()
        self.dmsmirror._copy_artifact.assert_not_called()
        self.assertIn("DMS failed on [get_artifact_info] with [500]", self.dmsmirror.logger.warning.call_args[0][0])

    def test_process_version__dms_server_error(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        self.args.retries_count = 1
        self.dmsmirror._dms_client.get_artifacts = unittest.mock.MagicMock(side_effect=HttpAPIError(code=503))
        self.dmsmirror._dms_client.get_artifacts.__name__ = "get_artifacts"
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.logger = unittest.mock.MagicMock()
        self.assertIsNone(self.dmsmirror.process_version("1", _component))
        self.dmsmirror.process_artifact.assert_not_called()
        self.assertIn("skipping the version", self.dmsmirror.logger.warning.call_args[0][0])

    def test_process_component__dms_server_error(self):
        _component = list(self.dmsmirror._components.keys()).pop()
        self.args.retries_count = 1
        self.dmsmirror._dms_client.get_versions = unittest.mock.MagicMock(side_effect=HttpAPIError(code=500))
        self.dmsmirror._dms_client.get_versions.__name__ = "get_versions"
        self.dmsmirror.process_version = unittest.mock.MagicMock()
        self.dmsmirror.logger = unittest.mock.MagicMock()
        # None, not an error string: the job doesn't fail
        self.assertIsNone(self.dmsmirror.process_component(_component))
        self.dmsmirror.process_version.assert_not_called()
        self.assertIn("skipping the component", self.dmsmirror.logger.warning.call_args[0][0])

    def test_generate_component_config__dms_server_error(self):
        self.args.retries_count = 1
        self.dmsmirror._dms_client.get_components = unittest.mock.MagicMock(side_effect=HttpAPIError(code=500))
        self.dmsmirror._dms_client.get_components.__name__ = "get_components"
        self.dmsmirror.logger = unittest.mock.MagicMock()
        self.assertIsNone(self.dmsmirror._generate_component_config({"dms_id": "new-comp", "ci_type_id": "new-comp"}))
        self.assertIn("DMS failed on [get_components] with [500]", self.dmsmirror.logger.warning.call_args[0][0])

    def test_dms_call_or_skip(self):
        self.args.retries_count = 1
        self.dmsmirror.logger = unittest.mock.MagicMock()
        _method = Mock(return_value=[])
        _method.__name__ = "get_versions"
        self.assertEqual(self.dmsmirror._make_dms_api_call_or_skip("the component [x]", _method, "x"), [])
        _method.assert_called_once_with("x")

        _method.side_effect = HttpAPIError(code=502)
        self.assertIs(self.dmsmirror._make_dms_api_call_or_skip("the component [x]", _method, "x"), DMS_UNAVAILABLE)
        self.assertEqual(self.dmsmirror.logger.warning.call_args[0][0],
                         "[?]: DMS failed on [get_versions] with [502], skipping the component [x]")

        for _error in [HttpAPIError(code=401), requests.exceptions.ConnectionError("down")]:
            _method.side_effect = _error
            with self.assertRaises(type(_error)):
                self.dmsmirror._make_dms_api_call_or_skip("the component [x]", _method, "x")

    def test_dms_call__client_error_not_retried(self):
        self.args.retries_count = 3
        for _code, _calls in [(400, 1), (404, 1), (429, 3), (503, 3)]:
            _method = Mock(side_effect=HttpAPIError(code=_code))
            _method.__name__ = "download_component"
            with unittest.mock.patch("oc_dms_mirror.dms_mirror.time.sleep") as _sleep:
                with self.assertRaises(HttpAPIError):
                    self.dmsmirror._make_dms_api_call_with_retries(_method)

            self.assertEqual(_method.call_count, _calls, _code)
            self.assertEqual(_sleep.call_count, _calls - 1, _code)

    def test_artifact_classifier_with_colon(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_colon")
        _version = "1"
        _name = "name"
        _classifier = "cl"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}-{_classifier}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "c_colon": f":{_classifier}",
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging,
                    "classifier": _classifier},
                "repositoryType":"MAVEN"}
        # with info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)
        # without info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_artifact_classifier_wo_delimeter(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$cl")
        _version="1"
        _name = "name"
        _classifier = "cl"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}-{_classifier}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "cl": _classifier,
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging,
                    "classifier": _classifier},
                "repositoryType":"MAVEN"}
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_artifact_classifier_with_hyphen(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_hyphen")
        _version="1"
        _name = "name"
        _classifier = "cl"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}-{_classifier}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "c_hyphen": f"-{_classifier}",
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging,
                    "classifier": _classifier},
                "repositoryType":"MAVEN"}

        # with info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)
        # without info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_artifact_empty_classifier_with_hyphen(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_hyphen")
        _version="1"
        _name = "name"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "c_hyphen": "",
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging},
                "repositoryType":"MAVEN"}

        # with info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)
        # without info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_artifact_empty_classifier_with_colon(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$c_colon")
        _version = "1"
        _name = "name"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "c_colon": "",
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging},
                "repositoryType":"MAVEN"}

        # with info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)

        # without info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_artifact_empty_classifier_wo_delimiter(self):
        # see config.json for appropriate test case
        _component, _ci_type, _artifact_type = self._get_artifact_test_case("$cl")
        _version = "1"
        _name = "name"
        _packaging = "pkg"
        # should be created with target gav
        _artifact = {"type": _artifact_type,
                     "fileName": f"{_name}-{_version}.{_packaging}",
                     "id": 1}
        _substitutes = {
                "at": _artifact_type,
                "n": _name,
                "v": _version,
                "p": _packaging,
                "cl": "",
                "prefix": self.args.mvn_prefix}
        _artifact_info = {
                "id": _artifact["id"],
                "type": _artifact_type,
                "fileName": _artifact["fileName"],
                "gav": {
                    "groupId": "com.example.artifact",
                    "artifactId": _name,
                    "version": _version,
                    "packaging": _packaging},
                "repositoryType":"MAVEN"}

        # with info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type,
                                       _ci_type, _substitutes, _artifact_info)
        # without info
        self._process_artifact_asserts(_component, _version, _artifact, _artifact_type, _ci_type, _substitutes)

    def test_copy_artifact(self):
        _component = "component"
        _artifact_type = "distribution"
        _artifact = {"type": _artifact_type,
                     "id": 10}
        _version = "1"
        _tgt_gav = f"{self.args.mvn_prefix}.{_component}:{_component}:{_version}:pkg"

        self.dmsmirror._dms_client.download_component = unittest.mock.MagicMock(return_value="OK")
        self.dmsmirror._dms_client.download_component.__name__ = 'download_component'
        self.dmsmirror._mvn_client.upload = unittest.mock.MagicMock(return_value="OK")

        self.dmsmirror._copy_artifact(_component, _version, _artifact, _tgt_gav)
        self.dmsmirror._dms_client.download_component.assert_called_once_with(
                _component, _version, _artifact.get('id'), write_to=unittest.mock.ANY)
        self.dmsmirror._mvn_client.upload.assert_called_once_with(
                _tgt_gav, repo=self.args.mvn_upload_repo, data=unittest.mock.ANY, pom=True)
        
    def test_process_component_webhook__ok(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock(return_value=None)
        self.dmsmirror.register_component = unittest.mock.MagicMock(return_value=None)

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.process_component_webhook(payload=payload)
        
        self.dmsmirror.register_component.assert_called_once_with(payload)
        
        self.assertEqual(self.dmsmirror.process_artifact.call_count, 2)
        
        expected_calls = [
            call({'artifactId': 'artifact-1'}, 'test-component', '1.0.0'),
            call({'artifactId': 'artifact-2'}, 'test-component', '1.0.0')
        ]
        self.dmsmirror.process_artifact.assert_has_calls(expected_calls)

    def test_process_component_webhook__wrong_event_type(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': 'SOME_OTHER_EVENT',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0'
            },
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        with self.assertRaises(Exception) as ctx:
            self.dmsmirror.process_component_webhook(payload=payload)

        self.assertIn("Event type is SOME_OTHER_EVENT", str(ctx.exception))

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_not_called()

    def test_process_component_webhook__wrong_event_type_is_not_an_error(self):
        self.dmsmirror.logger = Mock()

        with self.assertRaises(EventSkipped):
            self.dmsmirror.process_component_webhook(payload={'type': 'REGISTER_COMPONENT_VERSION_ARTIFACT'})

        self.dmsmirror.logger.info.assert_called_once()
        self.dmsmirror.logger.error.assert_not_called()

    def test_process_component_webhook__missing_component_version(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': self.dmsmirror.DmsEventType.PUBLISH_COMPONENT_VERSION.value,
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        with self.assertRaises(ValueError) as ctx:
            self.dmsmirror.process_component_webhook(payload=payload)

        self.assertIn("Missing or invalid componentVersion", str(ctx.exception))

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_not_called()

    def test_process_component_webhook__component_version_not_dict(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': self.dmsmirror.DmsEventType.PUBLISH_COMPONENT_VERSION.value,
            'componentVersion': "invalid",
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        with self.assertRaises(ValueError):
            self.dmsmirror.process_component_webhook(payload=payload)

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_not_called()

    def test_process_component_webhook__missing_component(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': self.dmsmirror.DmsEventType.PUBLISH_COMPONENT_VERSION.value,
            'componentVersion': {
                'version': '1.0.0'
            },
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        with self.assertRaises(ValueError) as ctx:
            self.dmsmirror.process_component_webhook(payload=payload)

        self.assertIn("Missing required fields", str(ctx.exception))

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_not_called()

    def test_process_component_webhook__missing_version(self):
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': self.dmsmirror.DmsEventType.PUBLISH_COMPONENT_VERSION.value,
            'componentVersion': {
                'component': 'test-component'
            },
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        with self.assertRaises(ValueError):
            self.dmsmirror.process_component_webhook(payload=payload)

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_not_called()

    def test_process_component_webhook__auto_register_disabled(self):
        self.dmsmirror._args.auto_register_component = False
        self.dmsmirror.process_artifact = unittest.mock.MagicMock()
        self.dmsmirror.register_component = unittest.mock.MagicMock()

        payload = {
            'type': self.dmsmirror.DmsEventType.PUBLISH_COMPONENT_VERSION.value,
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0'
            },
            'artifacts': [{'artifactId': 'artifact-1'}]
        }

        self.dmsmirror.process_component_webhook(payload=payload)

        self.dmsmirror.register_component.assert_not_called()
        self.dmsmirror.process_artifact.assert_called_once()

    def test_register_component__ok(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("test-component")
        self.dmsmirror.pg_client.post_new_component.assert_called_once()
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

        args, kwargs = self.dmsmirror.pg_client.post_new_component.call_args
        register_payload = args[0]

        self.assertEqual(register_payload["ci_type_id"], "test-component")
        self.assertEqual(register_payload["ci_type_group_id"], "test-component")
        self.assertEqual(register_payload["name"], "Test Component")
        self.assertEqual(register_payload["is_standard"], "Y")
        self.assertEqual(register_payload["is_deliverable"], True)
        self.assertEqual(register_payload["dms_id"], "test-component")

    def test_register_component__non_deliverable(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': ["non-deliverable"],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("test-component")
        self.dmsmirror.pg_client.post_new_component.assert_called_once()

        args, kwargs = self.dmsmirror.pg_client.post_new_component.call_args
        register_payload = args[0]

        self.assertEqual(register_payload["ci_type_id"], "test-component")
        self.assertEqual(register_payload["name"], "Test Component")
        self.assertEqual(register_payload["is_standard"], "Y")
        self.assertEqual(register_payload["is_deliverable"], False)
        self.assertEqual(register_payload["dms_id"], "test-component")

    # For backward compability
    def test_register_component__no_labels(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("test-component")
        self.dmsmirror.pg_client.post_new_component.assert_called_once()

        args, kwargs = self.dmsmirror.pg_client.post_new_component.call_args
        register_payload = args[0]

        self.assertEqual(register_payload["ci_type_id"], "test-component")
        self.assertEqual(register_payload["name"], "Test Component")
        self.assertEqual(register_payload["is_standard"], "Y")
        self.assertEqual(register_payload["is_deliverable"], False)
        self.assertEqual(register_payload["dms_id"], "test-component")

    def test_register_component__component_registered(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value=Mock(status_code=200)
        )
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("test-component")
        self.dmsmirror.pg_client.post_new_component.assert_not_called()

    def test_register_component__component_test(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value=Mock(status_code=200)
        )
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': ['test-component'],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_not_called()
        self.dmsmirror.pg_client.post_new_component.assert_not_called()

    def test_register_component__component_test_and_non_deliverable(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value=Mock(status_code=200)
        )
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': ['test-component', 'non-deliverable'],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_not_called()
        self.dmsmirror.pg_client.post_new_component.assert_not_called()

    def test_register_component__no_gav_template(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value=Mock(status_code=404)
        )
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )
        self.dmsmirror._gav_template = None
        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("test-component")
        self.dmsmirror.pg_client.post_new_component.assert_not_called()

    def test_get_ci_type_group_id__no_parent(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock()
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()

        self.assertEqual(self.dmsmirror.get_ci_type_group_id("test-component", None), "test-component")

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_not_called()
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

    def test_get_ci_type_group_id__parent_not_registered(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()

        self.assertEqual(
            self.dmsmirror.get_ci_type_group_id("test-component", "parent-component"), "test-component")

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("parent-component")
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

    def test_get_ci_type_group_id__parent_without_group(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value={"ci_type_id": "PARENT", "dms_id": "parent-component"}
        )
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock(side_effect=HttpAPIError(code=404))

        self.assertEqual(
            self.dmsmirror.get_ci_type_group_id("test-component", "parent-component"), "test-component")

        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_called_once_with("PARENT")

    def test_register_component__parent_lookup_error(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            side_effect=[HttpAPIError(code=404), {"ci_type_id": "PARENT", "dms_id": "parent-component"}]
        )
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock(side_effect=HttpAPIError(code=500))
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None,
                'parentComponent': 'parent-component'
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        with self.assertRaises(HttpAPIError):
            self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.post_new_component.assert_not_called()

    def test_register_component__parent_group(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            side_effect=[HttpAPIError(code=404), {"ci_type_id": "PARENT", "dms_id": "parent-component"}]
        )
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock(
            return_value={"ci_type_id": "PARENT", "ci_type_group_id": "PARENTGRP"}
        )
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        payload = {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'test-component',
                'version': '1.0.0',
                'displayName': 'Test Component',
                'labels': [],
                'clientCode': None,
                'parentComponent': 'parent-component'
            },
            'artifacts': [
                {'artifactId': 'artifact-1'},
                {'artifactId': 'artifact-2'}
            ]
        }

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_has_calls(
            [call("test-component"), call("parent-component")])
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_called_once_with("PARENT")
        self.dmsmirror.pg_client.post_new_component.assert_called_once()

        args, kwargs = self.dmsmirror.pg_client.post_new_component.call_args
        register_payload = args[0]

        self.assertEqual(register_payload["ci_type_id"], "test-component")
        self.assertEqual(register_payload["ci_type_group_id"], "PARENTGRP")

    def test_get_ci_type_group_id__solution(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock()
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()

        self.assertEqual(
            self.dmsmirror.get_ci_type_group_id("neo-solution-acba", None, is_solution=True), "client-solution")

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_not_called()
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

    def test_get_ci_type_group_id__solution_with_parent(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(
            return_value={"ci_type_id": "dmp-bundle", "dms_id": "dmp-bundle"}
        )
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock(
            return_value={"ci_type_id": "dmp-bundle", "ci_type_group_id": "dmp-bundle"}
        )

        self.assertEqual(
            self.dmsmirror.get_ci_type_group_id("kazkmf-dmp-bundle", "dmp-bundle", is_solution=True), "dmp-bundle")

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("dmp-bundle")
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_called_once_with("dmp-bundle")

    def test_get_ci_type_group_id__solution_parent_not_registered(self):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()

        self.assertEqual(
            self.dmsmirror.get_ci_type_group_id("neo-solution-acba", "parent-component", is_solution=True),
            "neo-solution-acba")

        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

    def _get_solution_payload(self, client_code, solution):
        return {
            'type': 'PUBLISH_COMPONENT_VERSION',
            'componentVersion': {
                'component': 'neo-solution-acba',
                'version': '1.0.0',
                'displayName': 'ACBA Neo Solution',
                'labels': [],
                'clientCode': client_code,
                'solution': solution
            },
            'artifacts': [
                {'artifactId': 'artifact-1'}
            ]
        }

    def _register_and_get_payload(self, payload):
        self.dmsmirror.pg_client.get_citypedms_by_dms_id = Mock(side_effect=HttpAPIError(code=404))
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id = Mock()
        self.dmsmirror.pg_client.post_new_component = Mock(
            return_value=Mock(status_code=201)
        )

        self.dmsmirror.register_component(payload=payload)

        self.dmsmirror.pg_client.get_citypedms_by_dms_id.assert_called_once_with("neo-solution-acba")
        self.dmsmirror.pg_client.get_citypeincs_by_citype_id.assert_not_called()

        args, kwargs = self.dmsmirror.pg_client.post_new_component.call_args
        return args[0]

    def test_register_component__client_solution(self):
        register_payload = self._register_and_get_payload(self._get_solution_payload("ARMACBA", True))

        self.assertEqual(register_payload["ci_type_group_id"], "client-solution")
        self.assertEqual(register_payload["is_standard"], "N")

    def test_register_component__client_not_solution(self):
        register_payload = self._register_and_get_payload(self._get_solution_payload("ARMACBA", False))

        self.assertEqual(register_payload["ci_type_group_id"], "neo-solution-acba")
        self.assertEqual(register_payload["is_standard"], "N")

    def test_register_component__solution_without_client(self):
        register_payload = self._register_and_get_payload(self._get_solution_payload(None, True))

        self.assertEqual(register_payload["ci_type_group_id"], "client-solution")
        self.assertEqual(register_payload["is_standard"], "N")

    def test_register_component__not_solution_without_client(self):
        register_payload = self._register_and_get_payload(self._get_solution_payload(None, False))

        self.assertEqual(register_payload["ci_type_group_id"], "neo-solution-acba")
        self.assertEqual(register_payload["is_standard"], "Y")
