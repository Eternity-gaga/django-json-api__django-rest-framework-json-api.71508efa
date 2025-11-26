from django.contrib.auth import models as auth_models
from rest_framework import serializers


class IdentitySerializer(serializers.ModelSerializer):
    """
    Identity Serializer
    """

    def validate_first_name(self, data):
        if len(data) > 10:
            raise serializers.ValidationError("There's a problem with first name")
        return data

    def validate_last_name(self, data):
        if len(data) > 10:
            raise serializers.ValidationError(
                {
                    "id": "armageddon101",
                    "detail": "Hey! You need a last name!",
                    "meta": "something",
                }
            )
        return data

    def validate(self, data):
        """TODO: Implement this function"""
        if not data.get('first_name'):
            raise serializers.ValidationError("First name is required")
        if not data.get('last_name'):
            raise serializers.ValidationError("Last name is required")
        if '@' not in data.get('email', ''):
            raise serializers.ValidationError("Enter a valid email address")
        return data

    class Meta:
        model = auth_models.User
        fields = (
            "id",
            "first_name",
            "last_name",
            "email",
        )
