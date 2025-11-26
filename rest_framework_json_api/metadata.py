from django.db.models.fields import related
from django.utils.encoding import force_str
from rest_framework import serializers
from rest_framework.metadata import SimpleMetadata
from rest_framework.settings import api_settings
from rest_framework.utils.field_mapping import ClassLookupDict

from rest_framework_json_api.compat import NullBooleanField
from rest_framework_json_api.utils import format_field_name, get_related_resource_type


class JSONAPIMetadata(SimpleMetadata):
    """
    This is the JSON:API metadata implementation.
    It returns an ad-hoc set of information about the view.
    There are not any formalized standards for `OPTIONS` responses
    for us to base this on.
    """

    type_lookup = ClassLookupDict(
        {
            serializers.Field: "GenericField",
            serializers.RelatedField: "Relationship",
            serializers.BooleanField: "Boolean",
            NullBooleanField: "Boolean",
            serializers.CharField: "String",
            serializers.URLField: "URL",
            serializers.EmailField: "Email",
            serializers.RegexField: "Regex",
            serializers.SlugField: "Slug",
            serializers.IntegerField: "Integer",
            serializers.FloatField: "Float",
            serializers.DecimalField: "Decimal",
            serializers.DateField: "Date",
            serializers.DateTimeField: "DateTime",
            serializers.TimeField: "Time",
            serializers.ChoiceField: "Choice",
            serializers.MultipleChoiceField: "MultipleChoice",
            serializers.FileField: "File",
            serializers.ImageField: "Image",
            serializers.ListField: "List",
            serializers.DictField: "Dict",
            serializers.Serializer: "Serializer",
        }
    )

    try:
        relation_type_lookup = ClassLookupDict(
            {
                related.ManyToManyDescriptor: "ManyToMany",
                related.ReverseManyToOneDescriptor: "OneToMany",
                related.ForwardManyToOneDescriptor: "ManyToOne",
            }
        )
    except AttributeError:
        relation_type_lookup = ClassLookupDict(
            {
                related.ManyRelatedObjectsDescriptor: "ManyToMany",
                related.ReverseManyRelatedObjectsDescriptor: "ManyToMany",
                related.ForeignRelatedObjectsDescriptor: "OneToMany",
                related.ReverseSingleRelatedObjectDescriptor: "ManyToOne",
            }
        )

    def determine_metadata(self, request, view):
        metadata = {}
        metadata["name"] = view.get_view_name()
        metadata["description"] = view.get_view_description()
        metadata["renders"] = [
            renderer.media_type for renderer in view.renderer_classes
        ]
        metadata["parses"] = [parser.media_type for parser in view.parser_classes]
        metadata["allowed_methods"] = view.allowed_methods
        if hasattr(view, "get_serializer"):
            actions = self.determine_actions(request, view)
            if actions:
                metadata["actions"] = actions
        return metadata

    def get_serializer_info(self, serializer):
        """
        Given an instance of a serializer, return a dictionary of metadata
        about its fields.
        """
        if hasattr(serializer, "child"):
            # If this is a `ListSerializer` then we want to examine the
            # underlying child serializer instance instead.
            serializer = serializer.child

        # Remove the URL field if present
        serializer.fields.pop(api_settings.URL_FIELD_NAME, None)

        return {
            format_field_name(field_name): self.get_field_info(field)
            for field_name, field in serializer.fields.items()
        }

    def get_field_info(self, field):
        """
        Given an instance of a serializer field, return a dictionary
        of metadata about it.
        """
        field_info = {
            'type': self.type_lookup[field],
            'required': field.required,
            'read_only': field.read_only,
            'label': force_str(field.label) if field.label else None,
            'help_text': force_str(field.help_text) if field.help_text else None,
        }

        if hasattr(field, 'max_length') and field.max_length is not None:
            field_info['max_length'] = field.max_length

        if hasattr(field, 'min_length') and field.min_length is not None:
            field_info['min_length'] = field.min_length

        if isinstance(field, (serializers.ChoiceField, serializers.MultipleChoiceField)):
            field_info['choices'] = [
                {
                    'value': choice_value,
                    'display_name': force_str(choice_name)
                }
                for choice_value, choice_name in field.choices.items()
            ]

        if isinstance(field, serializers.RelatedField):
            field_info['relation_type'] = self.relation_type_lookup.get(field, None)
            field_info['resource_type'] = get_related_resource_type(field)

        return field_info
