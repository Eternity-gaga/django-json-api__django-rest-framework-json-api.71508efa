import re

from django_filters.rest_framework import DjangoFilterBackend
from rest_framework.exceptions import ValidationError
from rest_framework.settings import api_settings

from rest_framework_json_api.utils import format_field_name, undo_format_field_name


class DjangoFilterBackend(DjangoFilterBackend):
    """
    A Django-style ORM filter implementation, using `django-filter`.

    This is not part of the JSON:API standard per-se, other than the requirement
    to use the `filter` keyword: This is an optional implementation of style of
    filtering in which each filter is an ORM expression as implemented by
    DjangoFilterBackend and seems to be in alignment with an interpretation of
    https://jsonapi.org/recommendations/#filtering, including relationship
    chaining. It also returns a 400 error for invalid filters.

    Filters can be:

    - A resource field
      equality test:

      ``?filter[qty]=123``

    - Apply other
      https://docs.djangoproject.com/en/stable/ref/models/querysets/#field-lookups
      operators:

      ``?filter[name.icontains]=bar`` or ``?filter[name.isnull]=true...``

    - Membership in
      a list of values:

      ``?filter[name.in]=abc,123,zzz`` (name in ['abc','123','zzz'])

    - Filters can be combined
      for intersection (AND):

      ``?filter[qty]=123&filter[name.in]=abc,123,zzz&filter[...]``

    - A related resource path
      can be used:

      ``?filter[inventory.item.partNum]=123456``

      where `inventory.item` is the relationship path.

    If you are also using rest_framework.filters.SearchFilter you'll want to customize
    the name of the query parameter for searching to make sure it doesn't conflict
    with a field name defined in the filterset.
    The recommended value is: `search_param="filter[search]"` but just make sure it's
    `filter[<something>]` to comply with the JSON:API spec requirement to use the filter
    keyword. The default is "search" unless overriden but it's used here just to make sure
    we don't complain about it being an invalid filter.
    """
    search_param = api_settings.SEARCH_PARAM
    filter_regex = re.compile(
        '^filter(?P<ldelim>\\[?)(?P<assoc>[\\w\\.\\-]*)(?P<rdelim>\\]?$)')

    def _validate_filter(self, keys, filterset_class):
        """
        Check that all the filter[key] are valid.

        :param keys: list of FilterSet keys
        :param filterset_class: :py:class:`django_filters.rest_framework.FilterSet`
        :raises ValidationError: if key not in FilterSet keys or no FilterSet.
        """
        if not filterset_class:
            raise ValidationError({
                api_settings.NON_FIELD_ERRORS_KEY: ['filterset_class not defined']
            })
        
        invalid_keys = set(keys) - set(filterset_class.get_filters().keys())
        if invalid_keys:
            raise ValidationError({
                api_settings.NON_FIELD_ERRORS_KEY: [
                    f"invalid filter key(s): {', '.join(invalid_keys)}"
                ]
            })

    def get_filterset(self, request, queryset, view):
        """
        Sometimes there's no `filterset_class` defined yet the client still
        requests a filter. Make sure they see an error too. This means
        we have to `get_filterset_kwargs()` even if there's no `filterset_class`.
        """
        filterset_class = self.get_filterset_class(view, queryset)
        kwargs = self.get_filterset_kwargs(request, queryset, view)
        
        if filterset_class is None and kwargs.get('data'):
            self._validate_filter(kwargs['data'].keys(), filterset_class)
        
        if filterset_class:
            return filterset_class(**kwargs)
        return None

    def get_filterset_kwargs(self, request, queryset, view):
        """
        Turns filter[<field>]=<value> into <field>=<value> which is what
        DjangoFilterBackend expects

        :raises ValidationError: for bad filter syntax
        """
        filter_kwargs = {}
        data = {}
        
        for key, value in request.query_params.items():
            match = self.filter_regex.match(key)
            if not match:
                continue
                
            if not (match.group('ldelim') == '[' and match.group('rdelim') == ']'):
                raise ValidationError({
                    api_settings.NON_FIELD_ERRORS_KEY: [
                        f"invalid filter syntax: {key}"
                    ]
                })
                
            field_name = match.group('assoc')
            if field_name == 'search' and key == self.search_param:
                continue
                
            data[field_name] = value
        
        return {
            'request': request,
            'data': data,
            'queryset': queryset,
        }

    def get_schema_operation_parameters(self, view):
        """
        Convert backend filter `name` to JSON:API-style `filter[name]`.
        For filters that are relationship paths, rewrite ORM-style `__` to our preferred `.`.
        For example: `blog__name__contains` becomes `filter[blog.name.contains]`.

        This is basically the reverse of `get_filterset_kwargs` above.
        """
        parameters = super().get_schema_operation_parameters(view)
        for parameter in parameters:
            if 'name' in parameter:
                # Convert Django-style __ to . notation
                parameter['name'] = f"filter[{parameter['name'].replace('__', '.')}]"
        return parameters
