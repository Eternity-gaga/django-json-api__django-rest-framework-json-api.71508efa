from collections.abc import Iterable

from django.core.exceptions import ImproperlyConfigured
from django.db.models import Model
from django.db.models.fields.related_descriptors import (
    ForwardManyToOneDescriptor,
    ManyToManyDescriptor,
    ReverseManyToOneDescriptor,
    ReverseOneToOneDescriptor,
)
from django.db.models.manager import Manager
from django.db.models.query import QuerySet
from django.urls import NoReverseMatch
from rest_framework import generics, viewsets
from rest_framework.exceptions import MethodNotAllowed, NotFound
from rest_framework.fields import get_attribute
from rest_framework.relations import PKOnlyObject
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.serializers import Serializer, SkipField

from rest_framework_json_api.exceptions import Conflict
from rest_framework_json_api.serializers import ResourceIdentifierObjectSerializer
from rest_framework_json_api.utils import (
    Hyperlink,
    get_included_resources,
    get_resource_type_from_instance,
    undo_format_link_segment,
)


class PreloadIncludesMixin:
    """
    This mixin provides a helper attributes to select or prefetch related models
    based on the include specified in the URL.

    __all__ can be used to specify a prefetch which should be done regardless of the include


    .. code:: python

        # When MyViewSet is called with ?include=author it will prefetch author and authorbio
        class MyViewSet(viewsets.ModelViewSet):
            queryset = Book.objects.all()
            prefetch_for_includes = {
                '__all__': [],
                'category.section': ['category']
            }
            select_for_includes = {
                '__all__': [],
                'author': ['author', 'author__authorbio'],
            }
    """

    def get_select_related(self, include):
        return getattr(self, "select_for_includes", {}).get(include, None)

    def get_prefetch_related(self, include):
        return getattr(self, "prefetch_for_includes", {}).get(include, None)

    def get_queryset(self, *args, **kwargs):
        qs = super().get_queryset(*args, **kwargs)

        included_resources = get_included_resources(
            self.request, self.get_serializer_class()
        )
        for included in included_resources + ["__all__"]:
            select_related = self.get_select_related(included)
            if select_related is not None:
                qs = qs.select_related(*select_related)

            prefetch_related = self.get_prefetch_related(included)
            if prefetch_related is not None:
                qs = qs.prefetch_related(*prefetch_related)

        return qs


class AutoPrefetchMixin:
    def get_queryset(self, *args, **kwargs):
        """This mixin adds automatic prefetching for OneToOne and ManyToMany fields."""
        qs = super().get_queryset(*args, **kwargs)

        included_resources = get_included_resources(
            self.request, self.get_serializer_class()
        )

        for included in included_resources + ["__all__"]:
            # If include was not defined, trying to resolve it automatically
            included_model = None
            levels = included.split(".")
            level_model = qs.model
            for level in levels:
                if not hasattr(level_model, level):
                    break
                field = getattr(level_model, level)
                field_class = field.__class__

                is_forward_relation = issubclass(
                    field_class, (ForwardManyToOneDescriptor, ManyToManyDescriptor)
                )
                is_reverse_relation = issubclass(
                    field_class, (ReverseManyToOneDescriptor, ReverseOneToOneDescriptor)
                )
                if not (is_forward_relation or is_reverse_relation):
                    break

                if level == levels[-1]:
                    included_model = field
                else:
                    if issubclass(field_class, ReverseOneToOneDescriptor):
                        model_field = field.related.field
                    else:
                        model_field = field.field

                    if is_forward_relation:
                        level_model = model_field.related_model
                    else:
                        level_model = model_field.model

            if included_model is not None:
                qs = qs.prefetch_related(included.replace(".", "__"))

        return qs


class RelatedMixin:
    """
    Mixing handling related links.

    This mixin handles all related entities, whose Serializers are declared
    in "related_serializers".
    """

    def retrieve_related(self, request, *args, **kwargs):
        serializer_kwargs = {}
        instance = self.get_related_instance()

        if hasattr(instance, "all"):
            instance = instance.all()

        if callable(instance):
            instance = instance()

        if instance is None:
            return Response(data=None)

        if isinstance(instance, Iterable):
            serializer_kwargs["many"] = True

        serializer = self.get_related_serializer(instance, **serializer_kwargs)
        return Response(serializer.data)

    def get_related_serializer(self, instance, **kwargs):
        serializer_class = self.get_related_serializer_class()
        kwargs.setdefault("context", self.get_serializer_context())
        return serializer_class(instance, **kwargs)

    def get_related_serializer_class(self):
        parent_serializer_class = self.get_serializer_class()

        if "related_field" in self.kwargs:
            field_name = self.get_related_field_name()

            assert hasattr(parent_serializer_class, "included_serializers") or hasattr(
                parent_serializer_class, "related_serializers"
            ), 'Either "included_serializers" or "related_serializers" should be configured'

            # Try get the class from related_serializers
            if hasattr(parent_serializer_class, "related_serializers"):
                _class = parent_serializer_class.related_serializers.get(
                    field_name, None
                )
                if _class is None:
                    raise NotFound

            elif hasattr(parent_serializer_class, "included_serializers"):
                _class = parent_serializer_class.included_serializers.get(
                    field_name, None
                )
                if _class is None:
                    raise NotFound

            return _class

        return parent_serializer_class

    def get_related_field_name(self):
        field_name = self.kwargs["related_field"]
        return undo_format_link_segment(field_name)

    def get_related_instance(self):
        parent_obj = self.get_object()
        parent_serializer_class = self.get_serializer_class()
        parent_serializer = parent_serializer_class(parent_obj)
        field_name = self.get_related_field_name()
        field = parent_serializer.fields.get(field_name, None)

        if field is not None:
            try:
                instance = field.get_attribute(parent_obj)
            except SkipField:
                instance = get_attribute(parent_obj, field.source_attrs)
            else:
                if isinstance(instance, PKOnlyObject):
                    # need whole object
                    instance = get_attribute(parent_obj, field.source_attrs)
            return instance
        else:
            try:
                return getattr(parent_obj, field_name)
            except AttributeError:
                raise NotFound


class ModelViewSet(
    AutoPrefetchMixin, PreloadIncludesMixin, RelatedMixin, viewsets.ModelViewSet
):
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]


class ReadOnlyModelViewSet(
    AutoPrefetchMixin, PreloadIncludesMixin, RelatedMixin, viewsets.ReadOnlyModelViewSet
):
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]


class RelationshipView(generics.GenericAPIView):
    serializer_class = ResourceIdentifierObjectSerializer
    self_link_view_name = None
    related_link_view_name = None
    field_name_mapping = {}
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_serializer_class(self):
        return self.serializer_class

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if self.self_link_view_name is None:
            raise ImproperlyConfigured(
                "RelationshipView missing self_link_view_name. Define RelationshipView.self_link_view_name, "
                "or override get_self_link_view_name()."
            )
        if self.related_link_view_name is None:
            raise ImproperlyConfigured(
                "RelationshipView missing related_link_view_name. Define RelationshipView.related_link_view_name, "
                "or override get_related_link_view_name()."
            )

    def get_url(self, name, view_name, kwargs, request):
        try:
            return reverse(
                view_name,
                kwargs=kwargs,
                request=request
            )
        except NoReverseMatch:
            return None

    def get_links(self):
        parent_obj = self.get_object()
        kwargs = getattr(self, 'kwargs', {})
        request = self.request

        self_link_kwargs = {**kwargs}
        if 'related_field' in self_link_kwargs:
            self_link_kwargs['related_field'] = self.get_related_field_name()

        related_link_kwargs = {**kwargs}
        if 'related_field' in related_link_kwargs:
            related_link_kwargs['related_field'] = self.get_related_field_name()

        return {
            'self': Hyperlink(
                self.get_url('self', self.self_link_view_name, self_link_kwargs, request),
                {'type': self.get_resource_type_from_instance(parent_obj)}
            ),
            'related': Hyperlink(
                self.get_url('related', self.related_link_view_name, related_link_kwargs, request),
                {'type': self.get_resource_type_from_instance(parent_obj)}
            )
        }

    def get(self, request, *args, **kwargs):
        instance = self.get_related_instance()
        serializer = self._instantiate_serializer(instance)
        return Response({
            'links': self.get_links(),
            'data': serializer.data
        })

    def remove_relationships(self, instance_manager, field):
        if isinstance(instance_manager, Manager):
            instance_manager = instance_manager.all()
        if isinstance(instance_manager, QuerySet):
            instance_manager.remove(field)
        else:
            setattr(instance_manager, field.field.name, None)
            instance_manager.save()

    def patch(self, request, *args, **kwargs):
        instance = self.get_related_instance()
        serializer = self._instantiate_serializer(instance, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=204)

    def post(self, request, *args, **kwargs):
        instance = self.get_related_instance()
        if isinstance(instance, Manager):
            instance = instance.all()
        serializer = self._instantiate_serializer(instance, data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(status=204)

    def delete(self, request, *args, **kwargs):
        instance = self.get_related_instance()
        serializer = self._instantiate_serializer(instance, data=request.data)
        serializer.is_valid(raise_exception=True)
        self.remove_relationships(instance, serializer.validated_data)
        return Response(status=204)

    def get_related_instance(self):
        parent_obj = self.get_object()
        field_name = self.get_related_field_name()
        try:
            return getattr(parent_obj, field_name)
        except AttributeError:
            raise NotFound

    def get_related_field_name(self):
        field_name = self.kwargs['related_field']
        return self.field_name_mapping.get(field_name, field_name)

    def _instantiate_serializer(self, instance):
        if isinstance(instance, (QuerySet, Manager)):
            return self.get_serializer(instance.all(), many=True)
        return self.get_serializer(instance)

    def get_resource_name(self):
        if not hasattr(self, '_resource_name'):
            if hasattr(self, 'model'):
                self._resource_name = get_resource_type_from_instance(self.model())
            else:
                raise ImproperlyConfigured(
                    "Could not determine resource_name. Either set RelationshipView.resource_name, "
                    "or override get_resource_name()."
                )
        return self._resource_name

    def set_resource_name(self, value):
        self._resource_name = value

    resource_name = property(get_resource_name, set_resource_name)
