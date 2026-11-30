from django import forms
from django.core.validators import FileExtensionValidator
from django.utils.translation import get_language

from .models import Category, Product, ProductFilterOption, ProductImage


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    widget = MultipleFileInput

    def clean(self, data, initial=None):
        if data in self.empty_values:
            return []
        if not isinstance(data, (list, tuple)):
            data = [data]
        cleaned_images = []
        for image in data:
            cleaned_images.append(super().clean(image, initial))
        return cleaned_images


class ProductEditorForm(forms.ModelForm):
    remove_gallery_image = forms.ModelChoiceField(
        queryset=ProductImage.objects.none(),
        required=False,
        widget=forms.HiddenInput(),
    )
    additional_images = MultipleImageField(
        required=False,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
        widget=MultipleFileInput(
            attrs={
                "class": "site-content-form-control",
                "accept": "image/jpeg,image/png,image/webp",
            }
        ),
    )
    display_order = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "site-content-form-control", "min": 1}
        ),
    )

    class Meta:
        model = Product
        fields = (
            "name",
            "name_en",
            "category",
            "description",
            "description_en",
            "price",
            "image",
            "image_url",
            "filter_options",
            "display_order",
            "is_active",
            "is_featured",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "name_en": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "category": forms.Select(attrs={"class": "site-content-form-control"}),
            "description": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 4}
            ),
            "description_en": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 4}
            ),
            "price": forms.NumberInput(
                attrs={"class": "site-content-form-control", "min": "0", "step": "0.01"}
            ),
            "image": forms.ClearableFileInput(
                attrs={"class": "site-content-form-control"}
            ),
            "image_url": forms.URLInput(
                attrs={"class": "site-content-form-control"}
            ),
            "filter_options": forms.CheckboxSelectMultiple(
                attrs={"class": "site-content-filter-options"}
            ),
            "display_order": forms.NumberInput(
                attrs={"class": "site-content-form-control", "min": 1}
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "site-content-form-checkbox"}
            ),
            "is_featured": forms.CheckboxInput(
                attrs={"class": "site-content-form-checkbox"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        english = get_language() == "en"
        labels = {
            "name": "Name (Russian)" if english else "Название",
            "name_en": "Name (English)" if english else "Название на английском",
            "category": "Category" if english else "Категория",
            "description": "Description (Russian)" if english else "Описание",
            "description_en": "Description (English)" if english else "Описание на английском",
            "price": "Price" if english else "Цена",
            "image": "Product photo" if english else "Фото товара",
            "image_url": "Photo URL (optional)" if english else "Ссылка на фото (необязательно)",
            "filter_options": "Filter options" if english else "Параметры фильтров",
            "display_order": "Display number" if english else "Номер отображения",
            "is_active": "Published" if english else "Опубликован",
            "is_featured": "Featured" if english else "Популярный товар",
            "additional_images": (
                "Product photos (first becomes main)"
                if english
                else "Фото товара (первое станет главным)"
            ),
        }
        for field_name, label in labels.items():
            self.fields[field_name].label = label
        self.fields["remove_gallery_image"].queryset = (
            ProductImage.objects.filter(product=self.instance)
            if self.instance.pk
            else ProductImage.objects.none()
        )
        self.fields["additional_images"].help_text = (
            "The first uploaded photo becomes the main photo. The previous main photo stays in the gallery."
            if english
            else "Первое загруженное фото станет главным. Прежнее главное фото останется в галерее."
        )
        if self.instance.pk:
            self.initial["display_order"] = self.instance.display_order + 1
        else:
            self.initial.setdefault("display_order", 1)
        self.fields["category"].queryset = Category.objects.all()
        self.fields["category"].label_from_instance = lambda category: category.localized_name
        self.fields["filter_options"].queryset = ProductFilterOption.objects.all()
        self.fields["filter_options"].required = False
        filter_type_labels = {
            ProductFilterOption.FilterType.SIZE: (
                "Size" if english else "Размер"
            ),
            ProductFilterOption.FilterType.COATING: (
                "Coating" if english else "Покрытие"
            ),
            ProductFilterOption.FilterType.DOUGH: (
                "Dough type" if english else "Вид теста"
            ),
            ProductFilterOption.FilterType.COLOR: (
                "Color" if english else "Цвет"
            ),
            ProductFilterOption.FilterType.OCCASION: (
                "Occasion" if english else "Повод"
            ),
            ProductFilterOption.FilterType.PACKAGING: (
                "Packaging" if english else "Упаковка"
            ),
        }
        filter_option_groups = []
        for filter_type in ProductFilterOption.FilterType.values:
            options = [
                (option.pk, option.localized_label)
                for option in self.fields["filter_options"].queryset.filter(
                    filter_type=filter_type
                )
            ]
            if options:
                filter_option_groups.append(
                    (
                        filter_type_labels[filter_type],
                        options,
                    )
                )
        self.fields["filter_options"].choices = filter_option_groups
        self.fields["filter_options"].help_text = (
            "Select all that apply."
            if english
            else "Отметьте все подходящие параметры."
        )
        self.fields["image"].widget.attrs["accept"] = "image/jpeg,image/png,image/webp"

    def save(self, commit=True):
        previous_image_name = (
            self.instance.image.name
            if self.instance.pk and self.instance.image
            else ""
        )
        product = super().save(commit=False)
        product.display_order -= 1
        if commit:
            product.save()
            self.save_m2m()
            uploaded_images = list(self.cleaned_data.get("additional_images") or [])
            if uploaded_images:
                next_order = product.gallery_images.count()
                main_image_was_uploaded = bool(self.files.get("image"))
                main_image_was_cleared = bool(self.data.get("image-clear"))
                if (
                    previous_image_name
                    and not main_image_was_cleared
                    and previous_image_name != product.image.name
                ):
                    ProductImage.objects.create(
                        product=product,
                        image=previous_image_name,
                        display_order=next_order,
                    )
                    next_order += 1
                if not main_image_was_uploaded:
                    if previous_image_name == product.image.name and previous_image_name:
                        ProductImage.objects.create(
                            product=product,
                            image=previous_image_name,
                            display_order=next_order,
                        )
                        next_order += 1
                    product.image = uploaded_images.pop(0)
                    product.save(update_fields=("image",))
                for offset, image in enumerate(uploaded_images):
                    ProductImage.objects.create(
                        product=product,
                        image=image,
                        display_order=next_order + offset,
                    )
            image_to_remove = self.cleaned_data.get("remove_gallery_image")
            if image_to_remove:
                image_name = image_to_remove.image.name
                image_to_remove.delete()
                if (
                    not Product.objects.filter(image=image_name).exists()
                    and not ProductImage.objects.filter(image=image_name).exists()
                ):
                    image_to_remove.image.storage.delete(image_name)
        return product


class CategoryEditorForm(forms.ModelForm):
    display_order = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "site-content-form-control", "min": 1}
        ),
    )

    class Meta:
        model = Category
        fields = (
            "name",
            "name_en",
            "description",
            "description_en",
            "image",
            "image_url",
            "display_order",
            "is_active",
        )
        widgets = {
            "name": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "name_en": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "description": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 4}
            ),
            "description_en": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 4}
            ),
            "image": forms.ClearableFileInput(
                attrs={"class": "site-content-form-control"}
            ),
            "image_url": forms.URLInput(
                attrs={"class": "site-content-form-control"}
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "site-content-form-checkbox"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        english = get_language() == "en"
        labels = {
            "name": "Name (Russian)" if english else "Название",
            "name_en": "Name (English)" if english else "Название на английском",
            "description": "Description (Russian)" if english else "Описание",
            "description_en": "Description (English)" if english else "Описание на английском",
            "image": "Category photo" if english else "Фото категории",
            "image_url": "Photo URL (optional)" if english else "Ссылка на фото (необязательно)",
            "display_order": "Display number" if english else "Номер отображения",
            "is_active": "Published" if english else "Опубликована",
        }
        for field_name, label in labels.items():
            self.fields[field_name].label = label
        if self.instance.pk:
            self.initial["display_order"] = self.instance.display_order + 1
        else:
            self.initial.setdefault("display_order", 1)
        self.fields["image"].widget.attrs["accept"] = "image/jpeg,image/png,image/webp"

    def save(self, commit=True):
        category = super().save(commit=False)
        category.display_order -= 1
        if commit:
            category.save()
        return category


class ProductFilterOptionEditorForm(forms.ModelForm):
    display_order = forms.IntegerField(
        min_value=1,
        widget=forms.NumberInput(
            attrs={"class": "site-content-form-control", "min": 1}
        ),
    )

    class Meta:
        model = ProductFilterOption
        fields = (
            "filter_type",
            "value",
            "label",
            "label_en",
            "description",
            "description_en",
            "display_order",
            "is_active",
        )
        widgets = {
            "filter_type": forms.Select(
                attrs={"class": "site-content-form-control"}
            ),
            "value": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "label": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "label_en": forms.TextInput(attrs={"class": "site-content-form-control"}),
            "description": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 3}
            ),
            "description_en": forms.Textarea(
                attrs={"class": "site-content-form-control", "rows": 3}
            ),
            "is_active": forms.CheckboxInput(
                attrs={"class": "site-content-form-checkbox"}
            ),
        }

    class Media:
        js = ("catalog/filter-option-editor.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        english = get_language() == "en"
        labels = {
            "filter_type": "Filter type" if english else "Тип фильтра",
            "value": "Code" if english else "Код",
            "label": "Name (Russian)" if english else "Название",
            "label_en": "Name (English)" if english else "Название на английском",
            "description": "Description (Russian)" if english else "Описание",
            "description_en": "Description (English)" if english else "Описание на английском",
            "display_order": "Display number" if english else "Номер отображения",
            "is_active": "Published" if english else "Опубликовано",
        }
        for field_name, label in labels.items():
            self.fields[field_name].label = label
        if self.instance.pk:
            self.initial["display_order"] = self.instance.display_order + 1
        else:
            self.initial.setdefault("display_order", 1)
        filter_type = (
            self.data.get("filter_type")
            if self.is_bound
            else self.instance.filter_type
            if self.instance.pk
            else self.initial.get("filter_type", ProductFilterOption.FilterType.SIZE)
        )
        self.show_filter_descriptions = filter_type in {
            ProductFilterOption.FilterType.COATING,
            ProductFilterOption.FilterType.DOUGH,
        }

    def save(self, commit=True):
        option = super().save(commit=False)
        option.display_order -= 1
        if commit:
            option.save()
        return option


class CatalogFilterForm(forms.Form):
    query = forms.CharField(required=False, max_length=100)
    search_mode = forms.ChoiceField(
        required=False,
        choices=(("all", "Везде"), ("name", "По названию")),
        initial="all",
    )
    categories = forms.ModelMultipleChoiceField(
        queryset=Category.objects.none(),
        required=False,
    )
    sizes = forms.MultipleChoiceField(required=False)
    coatings = forms.MultipleChoiceField(required=False)
    doughs = forms.MultipleChoiceField(required=False)
    colors = forms.MultipleChoiceField(required=False)
    occasions = forms.MultipleChoiceField(required=False)
    packaging = forms.MultipleChoiceField(required=False)
    min_price = forms.DecimalField(required=False, min_value=0)
    max_price = forms.DecimalField(required=False, min_value=0)
    sort = forms.ChoiceField(
        required=False,
        choices=(
            ("popular", "По популярности"),
            ("price_asc", "Сначала недорогие"),
            ("price_desc", "Сначала дорогие"),
            ("name", "По названию"),
        ),
        initial="popular",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categories"].queryset = Category.objects.filter(is_active=True)
        options = ProductFilterOption.objects.filter(is_active=True)
        for field_name, filter_type in (
            ("sizes", ProductFilterOption.FilterType.SIZE),
            ("coatings", ProductFilterOption.FilterType.COATING),
            ("doughs", ProductFilterOption.FilterType.DOUGH),
            ("colors", ProductFilterOption.FilterType.COLOR),
            ("occasions", ProductFilterOption.FilterType.OCCASION),
            ("packaging", ProductFilterOption.FilterType.PACKAGING),
        ):
            self.fields[field_name].choices = tuple(
                (option.value, option.localized_label)
                for option in options.filter(filter_type=filter_type)
            )
        if get_language() == "en":
            self.fields["search_mode"].choices = (
                ("all", "Everywhere"),
                ("name", "By name"),
            )
            self.fields["sort"].choices = (
                ("popular", "Most popular"),
                ("price_asc", "Price: low to high"),
                ("price_desc", "Price: high to low"),
                ("name", "Name"),
            )

    def clean(self):
        cleaned_data = super().clean()
        min_price = cleaned_data.get("min_price")
        max_price = cleaned_data.get("max_price")
        if min_price is not None and max_price is not None and min_price > max_price:
            message = (
                "The upper limit must be greater than or equal to the lower limit."
                if get_language() == "en"
                else "Укажите верхнюю границу не меньше нижней."
            )
            self.add_error("max_price", message)
        return cleaned_data
