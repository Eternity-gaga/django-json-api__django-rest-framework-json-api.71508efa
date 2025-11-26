from django.contrib.auth import models as auth_models
from rest_framework import serializers


class IdentitySerializer(serializers.ModelSerializer):
    """
    Identity Serializer
    """

    def validate_first_name(self, data):
        """TODO: Implement this function"""
        if not data or len(data) > 10:
            raise serializers.ValidationError(
                {
                    "id": "armageddon101",
                    "detail": "First name must be between 1 and 10 characters!",
                    "meta": "something",
                }
            )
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
        if data["first_name"] == data["last_name"]:
            raise serializers.ValidationError(
                "First name cannot be the same as last name!"
            )
        return data

    class Meta:
        model = auth_models.User
        fields = (
            "id",
            "first_name",
            "last_name",
            "email",
        )
