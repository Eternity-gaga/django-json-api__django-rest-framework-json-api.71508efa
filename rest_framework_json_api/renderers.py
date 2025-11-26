"""
Renderers
"""
import copy
from collections import defaultdict
from collections.abc import Iterable

import inflection
from django.db.models import Manager
from django.template import loader
from django.utils.encoding import force_str
from rest_framework import relations, renderers
from rest_framework.fields import SkipField, get_attribute
from rest_framework.relations import PKOnlyObject
from rest_framework.serializers import ListSerializer, Serializer
from rest_framework.settings import api_settings

import rest_framework_json_api
from rest_framework_json_api import utils
from rest_framework_json_api.relations import (
    HyperlinkedMixin,
    ResourceRelatedField,
    SkipDataMixin,
)


class JSONRenderer(renderers.JSONRenderer):
    """
    The `JSONRenderer` exposes a number of methods that you may override if you need highly
    custom rendering control.

    Render a JSON response per the JSON:API spec:

    .. code-block:: json

        {
          "data": [
            {
              "type": "companies",
              "id": "1",
              "attributes": {
                "name": "Mozilla",
                "slug": "mozilla",
                "date-created": "2014-03-13 16:33:37"
              }
            }
          ]
        }
    """
    media_type = 'application/vnd.api+json'
    format = 'vnd.api+json'

    @classmethod
    def extract_attributes(cls, fields, resource):
        """
        Builds the `attributes` object of the JSON:API resource object.
        """
        attributes = {}
        for field_name, field in fields.items():
            if field_name == 'id' or field.write_only or isinstance(field, relations.RelatedField):
                continue
            if field.read_only and resource.get(field_name) is None:
                continue
            attribute = field.get_attribute(resource)
            if attribute is None:
                continue
            attributes[field_name] = attribute
        return attributes

    @classmethod
    def extract_relationships(cls, fields, resource, resource_instance):
        """
        Builds the relationships top level object based on related serializers.
        """
        relationships = {}
        for field_name, field in fields.items():
            if isinstance(field, relations.RelatedField):
                relation_instance = cls.extract_relation_instance(field, resource_instance)
                if relation_instance is None:
                    relationships[field_name] = {'data': None}
                    continue
                if isinstance(field, (ResourceRelatedField, HyperlinkedMixin)):
                    relationships[field_name] = {
                        'data': field.get_links(resource_instance)
                    }
                elif isinstance(field, relations.ManyRelatedField):
                    relationships[field_name] = {
                        'data': [
                            {'type': utils.get_resource_type_from_instance(related), 'id': str(related.pk)}
                            for related in relation_instance
                        ]
                    }
                else:
                    relationships[field_name] = {
                        'data': {
                            'type': utils.get_resource_type_from_instance(relation_instance),
                            'id': str(relation_instance.pk)
                        }
                    }
        return relationships

    @classmethod
    def extract_relation_instance(cls, field, resource_instance):
        """
        Determines what instance represents given relation and extracts it.
        """
        try:
            relation_instance = field.get_attribute(resource_instance)
        except SkipField:
            return None
        if relation_instance is None:
            return None
        if isinstance(relation_instance, Manager):
            relation_instance = relation_instance.all()
        if isinstance(relation_instance, PKOnlyObject):
            return None
        return relation_instance

    @classmethod
    def extract_included(cls, fields, resource, resource_instance,
        included_resources, included_cache):
        """
        Adds related data to the top level included key when the request includes
        ?include=example,example_field2
        """
        included = []
        for field_name, field in fields.items():
            if not isinstance(field, relations.RelatedField):
                continue
            relation_instance = cls.extract_relation_instance(field, resource_instance)
            if relation_instance is None:
                continue
            if isinstance(relation_instance, Iterable):
                for related_instance in relation_instance:
                    included.extend(
                        cls.build_json_resource_obj(
                            field.child.get_fields(),
                            field.child.to_representation(related_instance),
                            related_instance,
                            utils.get_resource_type_from_instance(related_instance),
                            field.child,
                            True
                        )
                    )
            else:
                included.extend(
                    cls.build_json_resource_obj(
                        field.get_fields(),
                        field.to_representation(relation_instance),
                        relation_instance,
                        utils.get_resource_type_from_instance(relation_instance),
                        field,
                        True
                    )
                )
        return included

    @classmethod
    def extract_meta(cls, serializer, resource):
        """
        Gathers the data from serializer fields specified in meta_fields and adds it to
        the meta object.
        """
        meta = getattr(serializer, 'get_meta', None)
        if callable(meta):
            return meta(resource)
        return None

    @classmethod
    def extract_root_meta(cls, serializer, resource):
        """
        Calls a `get_root_meta` function on a serializer, if it exists.
        """
        root_meta = getattr(serializer, 'get_root_meta', None)
        if callable(root_meta):
            return root_meta(resource)
        return None

    @classmethod
    def build_json_resource_obj(cls, fields, resource, resource_instance,
        resource_name, serializer, force_type_resolution=False):
        """
        Builds the resource object (type, id, attributes) and extracts relationships.
        """
        resource_data = {
            'type': resource_name,
            'id': str(resource.get('id')),
            'attributes': cls.extract_attributes(fields, resource),
            'relationships': cls.extract_relationships(fields, resource, resource_instance),
        }
        meta = cls.extract_meta(serializer, resource)
        if meta is not None:
            resource_data['meta'] = meta
        return [resource_data]

    def render_relationship_view(self, data, accepted_media_type=None,
        renderer_context=None):
        view = renderer_context.get('view')
        serializer = view.get_serializer(data)
        resource = serializer.data
        return super().render(
            {'data': resource},
            accepted_media_type,
            renderer_context
        )

    def render_errors(self, data, accepted_media_type=None,
        renderer_context=None):
        return super().render(
            {'errors': data},
            accepted_media_type,
            renderer_context
        )

    def render(self, data, accepted_media_type=None, renderer_context=None):
        if data is None:
            return bytes()
        renderer_context = renderer_context or {}
        view = renderer_context.get('view')
        request = renderer_context.get('request')
        response = renderer_context.get('response')
        if response and response.exception:
            return self.render_errors(data, accepted_media_type, renderer_context)
        if view and hasattr(view, 'get_serializer'):
            serializer = view.get_serializer(data)
            resource_name = utils.get_resource_name(renderer_context, serializer)
            resource_data = serializer.data
            included_resources = utils.get_included_resources(request)
            included_cache = {}
            result = {
                'data': self.build_json_resource_obj(
                    serializer.get_fields(),
                    resource_data,
                    data,
                    resource_name,
                    serializer
                )
            }
            if included_resources:
                result['included'] = self.extract_included(
                    serializer.get_fields(),
                    resource_data,
                    data,
                    included_resources,
                    included_cache
                )
            root_meta = self.extract_root_meta(serializer, resource_data)
            if root_meta is not None:
                result['meta'] = root_meta
            return super().render(
                result,
                accepted_media_type,
                renderer_context
            )
        return super().render(data, accepted_media_type, renderer_context)


class BrowsableAPIRenderer(renderers.BrowsableAPIRenderer):
    template = "rest_framework_json_api/api.html"
    includes_template = "rest_framework_json_api/includes.html"

    def get_context(self, data, accepted_media_type, renderer_context):
        context = super().get_context(data, accepted_media_type, renderer_context)
        view = renderer_context["view"]

        context["includes_form"] = self.get_includes_form(view)

        return context

    @classmethod
    def _get_included_serializers(cls, serializer, prefix="", already_seen=None):
        if not already_seen:
            already_seen = set()

        if serializer in already_seen:
            return []

        included_serializers = []
        already_seen.add(serializer)

        for include, included_serializer in getattr(
            serializer, "included_serializers", dict()
        ).items():
            included_serializers.append(f"{prefix}{include}")
            included_serializers.extend(
                cls._get_included_serializers(
                    included_serializer,
                    f"{prefix}{include}.",
                    already_seen=already_seen,
                )
            )

        return included_serializers

    def get_includes_form(self, view):
        try:
            if "related_field" in view.kwargs:
                serializer_class = view.get_related_serializer_class()
            else:
                serializer_class = view.get_serializer_class()
        except AttributeError:
            return

        if not hasattr(serializer_class, "included_serializers"):
            return

        template = loader.get_template(self.includes_template)
        context = {"elements": self._get_included_serializers(serializer_class)}
        return template.render(context)
