from functools import wraps

from django.contrib.auth.decorators import user_passes_test
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.forms import DateField
from django.forms import modelformset_factory
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from catalog.forms import (
    CategoryEditorForm,
    ProductEditorForm,
    ProductFilterOptionEditorForm,
)
from catalog.cart_forms import (
    COATING_OPTIONS as CART_COATING_OPTIONS,
    DOUGH_OPTIONS as CART_DOUGH_OPTIONS,
    PACKAGING_OPTIONS as CART_PACKAGING_OPTIONS,
)
from catalog.models import Category, Product, ProductFilterOption
from user.models import CustomerProfile

from .calculator import (
    COATING_CHOICES,
    DELIVERY_CHOICES,
    ENGLISH_CHOICES,
    FLAVOR_CHOICES,
    PACKAGING_CHOICES,
    PAYMENT_CHOICES,
    SHAPE_CHOICES,
    SIZE_CHOICES,
    calculate_quote,
    localized_calculator_options,
    localized_choices,
    normalize_calculator_pricing,
)
from .cache import cache_public_page
from .email_utils import send_order_confirmation_email
from .forms import (
    AdminFeedbackStatusForm,
    AdminOrderStatusForm,
    AboutPromiseForm,
    AboutStatForm,
    AboutStorySectionForm,
    AboutValueCardForm,
    AboutValuesHeadingForm,
    BusinessClientsCalculatorForm,
    BusinessClientsCardForm,
    BusinessClientsPaymentHeadingForm,
    BusinessClientsSectionHeadingForm,
    BusinessClientsSectionTitleForm,
    CalculatorPricingForm,
    ContactRequisitesForm,
    ContactDetailsForm,
    DeliveryHelpCardForm,
    DeliveryMethodsCardForm,
    DeliveryPickupDetailForm,
    DeliveryPickupHeadingForm,
    DeliverySectionHeadingForm,
    CatalogPromoCardForm,
    FAQQuestionForm,
    FeedbackForm,
    HomeAboutSectionForm,
    HomeHeroSlideBaseFormSet,
    HOME_HERO_SLIDE_DEFAULTS,
    HomeHeroSlideForm,
    MAX_ATTACHMENT_COUNT,
    MAX_ATTACHMENT_SIZE,
    PackagingCardForm,
    PartnershipDirectionForm,
    PartnershipSuccessForm,
    PreorderForm,
    SiteContentBlockForm,
    SiteFaviconForm,
    SitePageContentForm,
)
from .models import (
    CalculatorSettings,
    CalculatorProductImage,
    CalculatorOptionImage,
    FeedbackSubmission,
    HomeHeroSlide,
    Preorder,
    PreorderAttachment,
    PreorderContract,
    SiteContentBlock,
    SiteFavicon,
    SitePageContent,
    SitePageSection,
)


def _save_site_page_section_formset(
    formset,
    queryset,
    page,
    group,
    instances=None,
):
    instances = instances if instances is not None else formset.save(commit=False)
    next_display_order = max(
        queryset.values_list("display_order", flat=True),
        default=-1,
    ) + 1
    has_display_order_field = "display_order" in formset.form.base_fields
    for instance in instances:
        instance.page = page
        instance.group = group
        if not instance.pk:
            if not has_display_order_field:
                instance.display_order = next_display_order
            next_display_order = max(
                next_display_order,
                instance.display_order + 1,
            )
        instance.save()
    formset.save_m2m()


SITE_CONTENT_PERMISSIONS = (
    "core.add_sitepagecontent",
    "core.change_sitepagecontent",
    "core.add_homeheroslide",
    "core.change_homeheroslide",
    "core.add_sitecontentblock",
    "core.change_sitecontentblock",
    "core.add_sitepagesection",
    "core.change_sitepagesection",
)

ORDER_CONFIGURATION_FIELDS = (
    ("product_name", ("Товар", "Product"), ()),
    ("flavor", ("Вкус", "Flavor"), FLAVOR_CHOICES),
    ("quantity", ("Количество", "Quantity"), ()),
    ("size", ("Размер", "Size"), SIZE_CHOICES),
    ("shape", ("Форма", "Shape"), SHAPE_CHOICES),
    ("coating", ("Покрытие", "Coating"), COATING_CHOICES),
    ("packaging", ("Упаковка", "Packaging"), PACKAGING_CHOICES),
    (
        "estimated_lead_time_days",
        ("Расчётный срок изготовления (дней)", "Estimated production time (days)"),
        (),
    ),
    ("delivery", ("Доставка", "Delivery"), DELIVERY_CHOICES),
    ("payment", ("Способ оплаты", "Payment method"), PAYMENT_CHOICES),
)


def _format_order_configuration(configuration, language_code):
    if not isinstance(configuration, dict):
        return {"items": [], "details": []}

    english = language_code == "en"
    if "items" in configuration:
        order_items = configuration["items"]
        if not isinstance(order_items, list):
            return {"items": [], "details": []}
        option_fields = (
            ("quantity", ("Количество", "Quantity"), None),
            ("size", ("Размер", "Size"), None),
            ("coating", ("Покрытие", "Coating"), CART_COATING_OPTIONS),
            ("dough", ("Тесто", "Dough"), CART_DOUGH_OPTIONS),
            ("packaging", ("Упаковка", "Packaging"), CART_PACKAGING_OPTIONS),
            ("unit_price", ("Цена за штуку", "Unit price"), None),
        )
        cart_option_translations = {
            "painting": "Hand-painted icing",
            "printing": "Printed icing",
            "classic": "Classic",
            "chocolate": "Chocolate",
            "vanilla": "Vanilla",
            "spiced": "Spiced",
            "gift_box": "Gift box",
            "kraft_box": "Kraft box",
            "individual": "Custom packaging",
            "none": "No packaging",
        }
        formatted_items = []
        for order_item in order_items:
            if not isinstance(order_item, dict):
                continue
            item_details = []
            for field_name, labels, choices in option_fields:
                if field_name not in order_item:
                    continue
                value = order_item[field_name]
                if choices:
                    value = dict(choices).get(value, value)
                    if english:
                        value = cart_option_translations.get(
                            order_item[field_name], value
                        )
                elif field_name == "size" and value not in (None, ""):
                    value = f"{value} {'cm' if english else 'см'}"
                elif field_name == "unit_price" and value not in (None, ""):
                    value = f"{value} {'RUB' if english else '₽'}"
                item_details.append(
                    {
                        "label": labels[1 if english else 0],
                        "value": "—" if value is None or value == "" else str(value),
                    }
                )
            formatted_items.append(
                {
                    "name": order_item.get(
                        "name",
                        "Product" if english else "Товар",
                    ),
                    "details": item_details,
                }
            )
        delivery_labels = ("Доставка", "Delivery")
        payment_labels = ("Способ оплаты", "Payment method")
        order_details = []
        for field_name, labels, choices in (
            ("delivery", delivery_labels, DELIVERY_CHOICES),
            ("payment", payment_labels, PAYMENT_CHOICES),
        ):
            if field_name not in configuration:
                continue
            value = dict(choices).get(
                configuration[field_name],
                configuration[field_name],
            )
            delivery_label = configuration.get(
                "delivery_label_en" if english else "delivery_label"
            )
            if field_name == "delivery" and delivery_label:
                value = delivery_label
            elif english:
                value = ENGLISH_CHOICES.get(field_name, {}).get(value, value)
            order_details.append(
                {
                    "label": labels[1 if english else 0],
                    "value": str(value),
                }
            )
        return {"items": formatted_items, "details": order_details}

    fields = {
        field[0]: (field[1], field[2]) for field in ORDER_CONFIGURATION_FIELDS
    }
    ordered_keys = [
        field[0] for field in ORDER_CONFIGURATION_FIELDS if field[0] in configuration
    ]
    ordered_keys.extend(
        field_name
        for field_name in configuration
        if field_name not in fields
        and field_name not in ("modifier_selections", "modifiers")
        and not field_name.endswith(("_label", "_label_en"))
    )
    formatted = []
    for field_name in ordered_keys:
        field = fields.get(field_name)
        if field is None:
            label = field_name
            value = configuration[field_name]
        else:
            labels, choices = field
            label = labels[1 if english else 0]
            value = configuration[field_name]
            snapshot_label = configuration.get(
                f"{field_name}_label_en" if english else f"{field_name}_label"
            )
            if snapshot_label:
                value = snapshot_label
            elif choices:
                localized_options = dict(choices)
                if english:
                    localized_options.update(ENGLISH_CHOICES.get(field_name, {}))
                value = localized_options.get(value, value)
        formatted.append(
            {
                "label": label,
                "value": "—" if value is None or value == "" else str(value),
            }
        )
    for selection in configuration.get("modifier_selections", []):
        if not isinstance(selection, dict):
            continue
        formatted.append(
            {
                "label": selection.get("group_en" if english else "group", "Option"),
                "value": selection.get("option_en" if english else "option", ""),
            }
        )
    return {"items": [], "details": formatted}


def _can_manage_site_content(user):
    return user.is_superuser or user.has_perms(SITE_CONTENT_PERMISSIONS)


def _staff_or_superuser_required(view):
    return user_passes_test(
        lambda user: user.is_active and (user.is_staff or user.is_superuser),
        login_url="accounts:login",
    )(view)


def _superuser_admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_superuser:
            return redirect("manager_dashboard")
        return view(request, *args, **kwargs)

    return wrapped


@_staff_or_superuser_required
@_superuser_admin_required
def admin_dashboard(request):
    user = request.user

    can_view_products = user.has_perm("catalog.view_product")
    can_view_categories = user.has_perm("catalog.view_category")
    can_view_filter_options = user.has_perm("catalog.view_productfilteroption")
    can_view_orders = user.has_perm("core.view_preorder")
    can_view_customers = user.has_perm("user.view_customerprofile")
    can_view_feedback = user.has_perm("core.view_feedbacksubmission")

    return render(
        request,
        "core/admin_dashboard.html",
        {
            "can_view_products": can_view_products,
            "can_add_products": user.has_perm("catalog.add_product"),
            "can_manage_site_content": _can_manage_site_content(user),
            "can_manage_calculator": user.has_perm("core.change_calculatorsettings"),
            "can_view_categories": can_view_categories,
            "can_add_categories": user.has_perm("catalog.add_category"),
            "can_view_filter_options": can_view_filter_options,
            "can_view_orders": can_view_orders,
            "can_view_customers": can_view_customers,
            "can_view_feedback": can_view_feedback,
            "product_count": Product.objects.count() if can_view_products else None,
            "active_product_count": (
                Product.objects.filter(is_active=True).count()
                if can_view_products
                else None
            ),
            "category_count": Category.objects.count() if can_view_categories else None,
            "new_order_count": (
                Preorder.objects.filter(status=Preorder.Status.NEW).count()
                if can_view_orders
                else None
            ),
            "customer_count": (
                CustomerProfile.objects.count() if can_view_customers else None
            ),
            "new_feedback_count": (
                FeedbackSubmission.objects.filter(
                    status=FeedbackSubmission.Status.NEW,
                    is_hidden=False,
                ).count()
                if can_view_feedback
                else None
            ),
            "recent_orders": (
                Preorder.objects.select_related("user").order_by("-created_at")[:5]
                if can_view_orders
                else ()
            ),
        },
    )


@_staff_or_superuser_required
@_superuser_admin_required
def calculator_settings(request):
    if not request.user.has_perm("core.change_calculatorsettings"):
        raise PermissionDenied

    settings_record, _ = CalculatorSettings.objects.get_or_create(pk=1)
    product_images = {
        product_image.product_value: product_image
        for product_image in settings_record.product_images.all()
    }
    option_images = {
        (option_image.option_group, option_image.option_value): option_image
        for option_image in settings_record.option_images.all()
    }
    if request.method == "POST":
        form = CalculatorPricingForm(
            request.POST,
            request.FILES,
            pricing=settings_record.pricing,
            product_images=product_images,
            option_images=option_images,
        )
        if form.is_valid():
            with transaction.atomic():
                settings_record.pricing = form.cleaned_data["pricing"]
                settings_record.save(update_fields=("pricing", "updated_at"))
                _save_calculator_product_images(settings_record, form, product_images)
                _save_calculator_option_images(settings_record, form, option_images)
            messages.success(
                request,
                "Calculator pricing saved."
                if request.LANGUAGE_CODE == "en"
                else "Настройки калькулятора сохранены.",
            )
            return redirect("calculator_settings")
    else:
        form = CalculatorPricingForm(
            pricing=settings_record.pricing,
            product_images=product_images,
            option_images=option_images,
        )

    return render(
        request,
        "core/calculator_settings.html",
        {
            "form": form,
            "field_groups": [
                (title, [form[name] for name in field_names])
                for title, field_names in form.field_groups
                if not all(name.startswith("size_multiplier_") for name in field_names)
            ],
            "legacy_size_multiplier_fields": [
                form[name]
                for _, field_names in form.field_groups
                for name in field_names
                if name.startswith("size_multiplier_")
            ],
            "legacy_delivery_cost_fields": form.legacy_delivery_cost_fields,
            "legacy_discount_tier_fields": form.legacy_discount_tier_fields,
            "product_groups": [
                {
                    "index": group["index"],
                    "fields": [form[name] for name in group["fields"]],
                    "original_value": group["original_value"],
                    "image_url": group["image_url"],
                    "sizes_field": group["sizes_field"],
                    "modifiers_field": group["modifiers_field"],
                    "lead_time_rules_field": group["lead_time_rules_field"],
                }
                for group in form.product_groups
            ],
            "configuration_editors": [
                {
                    **editor,
                    "field": editor["field"],
                }
                for editor in form.configuration_editors
            ],
            "option_image_groups": [
                {
                    "key": group["key"],
                    "title": group["title"],
                    "count_field": form[f'option_{group["key"]}_count'],
                    "items": [
                        {
                            "title": item["title"],
                            "value_field": form[item["value_field_name"]],
                            "fields": [
                                form[field_name]
                                for field_name in item["field_names"]
                            ],
                            "image_url": item["image_url"],
                        }
                        for item in group["items"]
                    ],
                }
                for group in form.option_image_groups
                if group["key"] == "packaging"
            ],
        },
    )


def _save_calculator_product_images(settings_record, form, existing_images):
    products = form.cleaned_data["pricing"]["products"]
    original_values = [
        form.cleaned_data.get(f"product_{index}_original_value", "")
        for index in range(len(products))
    ]
    retained_values = {
        value for value in original_values if value in existing_images
    }

    for value, product_image in existing_images.items():
        if value not in retained_values:
            product_image.image.delete(save=False)
            product_image.delete()
        else:
            product_image.product_value = f"pending-{product_image.pk}"
            product_image.save(update_fields=("product_value",))

    used_values = set()
    for index, product in enumerate(products):
        original_value = original_values[index]
        product_image = None
        if original_value in retained_values and original_value not in used_values:
            product_image = existing_images[original_value]
            used_values.add(original_value)

        uploaded_image = form.cleaned_data.get(f"product_{index}_image")
        if uploaded_image is False:
            if product_image:
                product_image.image.delete(save=False)
                product_image.delete()
        elif isinstance(uploaded_image, UploadedFile):
            if product_image:
                previous_image = product_image.image
                product_image.product_value = product["value"]
                product_image.image = uploaded_image
                product_image.save()
                previous_image.delete(save=False)
            else:
                CalculatorProductImage.objects.create(
                    calculator_settings=settings_record,
                    product_value=product["value"],
                    image=uploaded_image,
                )
        elif product_image:
            product_image.product_value = product["value"]
            product_image.save(update_fields=("product_value",))


def _save_calculator_option_images(settings_record, form, existing_images):
    for (group, value), image_input in form.cleaned_data[
        "option_image_inputs"
    ].items():
        option_image = existing_images.get((group, value))
        uploaded_image = form.cleaned_data.get(image_input["image_name"])
        label = image_input["label"]
        label_en = image_input["label_en"]

        if option_image is None:
            if isinstance(uploaded_image, UploadedFile):
                option_image = CalculatorOptionImage(
                    calculator_settings=settings_record,
                    option_group=group,
                    option_value=value,
                    image=uploaded_image,
                )
            else:
                continue
        elif uploaded_image is False and option_image.image:
            option_image.image.delete(save=False)
        elif isinstance(uploaded_image, UploadedFile):
            previous_image = option_image.image
            option_image.image = uploaded_image
            option_image.label = label
            option_image.label_en = label_en
            option_image.save()
            if previous_image:
                previous_image.delete(save=False)
            continue

        option_image.label = label
        option_image.label_en = label_en
        option_image.save()


@_staff_or_superuser_required
def site_favicon_settings(request):
    if not _can_manage_site_content(request.user):
        return redirect("manager_dashboard")

    favicon = SiteFavicon.objects.filter(pk=1).first() or SiteFavicon(pk=1)
    form = SiteFaviconForm(
        request.POST if request.method == "POST" else None,
        request.FILES if request.method == "POST" else None,
        instance=favicon,
    )
    if request.method == "POST":
        if form.is_valid():
            previous_image = favicon.image
            favicon = form.save(commit=False)
            favicon.pk = 1
            favicon.save()
            if previous_image and previous_image.name != favicon.image.name:
                previous_image.delete(save=False)
            messages.success(
                request,
                "Favicon updated."
                if request.LANGUAGE_CODE == "en"
                else "Фавикон обновлён.",
            )
            return redirect("site_favicon_settings")
        messages.error(
            request,
            "Please choose a valid image."
            if request.LANGUAGE_CODE == "en"
            else "Выберите корректное изображение.",
        )

    return render(
        request,
        "core/site_favicon_settings.html",
        {"favicon_form": form, "site_favicon": favicon},
    )


@_staff_or_superuser_required
def site_content_manager(request, block_id=None):
    if not _can_manage_site_content(request.user):
        return redirect("manager_dashboard")

    block = get_object_or_404(SiteContentBlock, pk=block_id) if block_id else None
    page_choices = dict(SiteContentBlock.Page.choices)
    selected_page = block.page if block else SiteContentBlock.Page.CATALOG
    if not block:
        selected_page = request.POST.get("page", selected_page) if request.method == "POST" else request.GET.get("page", selected_page)

    if selected_page not in page_choices:
        raise Http404("Unknown site content page.")

    page_content = SitePageContent.objects.filter(page=selected_page).first()
    form = None
    content_form = None
    slide_formset = None
    home_about_form = None
    about_story_form = None
    about_stats_formset = None
    about_promises_formset = None
    about_values_formset = None
    about_values_heading_form = None
    contact_details_form = None
    contact_requisites_form = None
    business_clients_contact_form = None
    business_clients_steps_heading_form = None
    business_clients_steps_formset = None
    business_clients_payment_heading_form = None
    business_clients_payment_formset = None
    business_clients_delivery_heading_form = None
    business_clients_delivery_formset = None
    business_clients_calculator_form = None
    partnership_directions_heading_form = None
    partnership_directions_formset = None
    partnership_success_heading_form = None
    partnership_success_formset = None
    delivery_methods_heading_form = None
    delivery_methods_formset = None
    delivery_pickup_heading_form = None
    delivery_pickup_formset = None
    delivery_help_heading_form = None
    delivery_help_formset = None
    faq_questions_formset = None
    packaging_options_heading_form = None
    packaging_options_formset = None
    packaging_gifts_heading_form = None
    packaging_gifts_formset = None
    packaging_extras_heading_form = None
    packaging_extras_formset = None
    catalog_promo_formset = None
    home_about_sections = (
        list(
            SitePageSection.objects.filter(
                page=SitePageSection.Page.HOME,
                group="home_about",
            ).order_by("display_order", "pk")
        )
        if selected_page == SitePageSection.Page.HOME
        else []
    )
    home_about_instance = home_about_sections[0] if home_about_sections else None
    home_about_secondary = (
        home_about_sections[1] if len(home_about_sections) > 1 else None
    )
    about_story_instance = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.ABOUT,
            group="story",
        )
        .order_by("display_order", "pk")
        .first()
        if selected_page == SitePageSection.Page.ABOUT
        else None
    )
    about_promises_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.ABOUT,
            group="promises",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.ABOUT
        else SitePageSection.objects.none()
    )
    about_stats_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.ABOUT,
            group="stats",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.ABOUT
        else SitePageSection.objects.none()
    )
    about_values_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.ABOUT,
            group="values",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.ABOUT
        else SitePageSection.objects.none()
    )
    about_values_heading_instance = about_values_queryset.first()
    contact_details_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.CONTACTS,
            group="details",
        ).order_by("display_order", "pk")
        if selected_page == SiteContentBlock.Page.ALL
        else SitePageSection.objects.none()
    )
    contact_requisites_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.CONTACTS,
            group="requisites",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.CONTACTS
        else SitePageSection.objects.none()
    )
    contact_requisites_instance = (
        contact_requisites_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.CONTACTS,
            group="requisites",
            display_order=0,
        )
    )
    business_clients_contacts_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="contacts",
        ).order_by("display_order", "pk")
        if selected_page == SiteContentBlock.Page.ALL
        else SitePageSection.objects.none()
    )
    business_clients_steps_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="steps",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        else SitePageSection.objects.none()
    )
    business_clients_payment_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="payment",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        else SitePageSection.objects.none()
    )
    business_clients_delivery_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="delivery",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        else SitePageSection.objects.none()
    )
    business_clients_calculator_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="calculator",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        else SitePageSection.objects.none()
    )
    business_clients_steps_heading_instance = (
        business_clients_steps_queryset.filter(is_active=True).first()
        or business_clients_steps_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="steps",
            display_order=0,
        )
    )
    business_clients_payment_heading_instance = (
        business_clients_payment_queryset.filter(is_active=True).first()
        or business_clients_payment_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="payment",
            display_order=0,
        )
    )
    business_clients_delivery_heading_instance = (
        business_clients_delivery_queryset.filter(is_active=True).first()
        or business_clients_delivery_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="delivery",
            display_order=0,
        )
    )
    business_clients_calculator_instance = (
        business_clients_calculator_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="calculator",
            display_order=0,
        )
    )
    partnership_directions_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.PARTNERSHIP,
            group="directions",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.PARTNERSHIP
        else SitePageSection.objects.none()
    )
    partnership_success_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.PARTNERSHIP,
            group="stats",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.PARTNERSHIP
        else SitePageSection.objects.none()
    )
    partnership_directions_heading_instance = (
        partnership_directions_queryset.filter(is_active=True).first()
        or partnership_directions_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.PARTNERSHIP,
            group="directions",
            display_order=0,
        )
    )
    partnership_success_heading_instance = (
        partnership_success_queryset.filter(is_active=True).first()
        or partnership_success_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.PARTNERSHIP,
            group="stats",
            display_order=0,
        )
    )
    delivery_methods_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.DELIVERY,
            group="methods",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.DELIVERY
        else SitePageSection.objects.none()
    )
    delivery_pickup_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.DELIVERY,
            group="pickup",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.DELIVERY
        else SitePageSection.objects.none()
    )
    delivery_help_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.DELIVERY,
            group="notes",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.DELIVERY
        else SitePageSection.objects.none()
    )
    delivery_methods_heading_instance = (
        delivery_methods_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.DELIVERY,
            group="methods",
            display_order=0,
        )
    )
    delivery_pickup_heading_instance = (
        delivery_pickup_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.DELIVERY,
            group="pickup",
            display_order=0,
        )
    )
    delivery_pickup_items_queryset = (
        delivery_pickup_queryset.exclude(
            pk=delivery_pickup_heading_instance.pk
        )
        if delivery_pickup_heading_instance.pk
        else delivery_pickup_queryset
    )
    delivery_help_heading_instance = (
        delivery_help_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.DELIVERY,
            group="notes",
            display_order=0,
        )
    )
    faq_questions_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.FAQ,
            group="questions",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.FAQ
        else SitePageSection.objects.none()
    )
    packaging_options_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.PACKAGING,
            group="options",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.PACKAGING
        else SitePageSection.objects.none()
    )
    packaging_gifts_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.PACKAGING,
            group="gifts",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.PACKAGING
        else SitePageSection.objects.none()
    )
    packaging_extras_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.PACKAGING,
            group="extras",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.PACKAGING
        else SitePageSection.objects.none()
    )
    packaging_options_heading_instance = (
        packaging_options_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.PACKAGING,
            group="options",
            display_order=0,
        )
    )
    packaging_gifts_heading_instance = (
        packaging_gifts_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.PACKAGING,
            group="gifts",
            display_order=0,
        )
    )
    packaging_extras_heading_instance = (
        packaging_extras_queryset.first()
        or SitePageSection(
            page=SitePageSection.Page.PACKAGING,
            group="extras",
            display_order=0,
        )
    )
    catalog_promos_queryset = (
        SitePageSection.objects.filter(
            page=SitePageSection.Page.CATALOG,
            group="promos",
        ).order_by("display_order", "pk")
        if selected_page == SitePageSection.Page.CATALOG
        else SitePageSection.objects.none()
    )

    if block:
        if request.method == "POST":
            form = SiteContentBlockForm(
                request.POST,
                request.FILES,
                instance=block,
            )
            if form.is_valid():
                saved_block = form.save()
                message = (
                    "Site content saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Контент сайта сохранён."
                )
                messages.success(request, message)
                return redirect("site_content_edit", block_id=saved_block.pk)
        else:
            form = SiteContentBlockForm(instance=block)
    else:
        if request.method == "POST" and request.POST.get("action") == "save_home_slides":
            slide_queryset = HomeHeroSlide.objects.all()
            slide_count = slide_queryset.count()
            slide_initial = list(HOME_HERO_SLIDE_DEFAULTS[slide_count:])
            slide_initial.append(
                {
                    "display_order": slide_count + len(slide_initial),
                    "is_active": False,
                }
            )
            SlideFormSet = modelformset_factory(
                HomeHeroSlide,
                form=HomeHeroSlideForm,
                formset=HomeHeroSlideBaseFormSet,
                extra=max(0, len(HOME_HERO_SLIDE_DEFAULTS) - slide_count) + 1,
            )
            slide_formset = SlideFormSet(
                request.POST,
                request.FILES,
                queryset=slide_queryset,
                initial=slide_initial,
                prefix="slides",
            )
            if slide_formset.is_valid():
                slide_formset.save()
                messages.success(
                    request,
                    "Home banners saved." if request.LANGUAGE_CODE == "en" else "Баннеры главной страницы сохранены.",
                )
                return redirect(f"{request.path}?page={SiteContentBlock.Page.HOME}")
        elif request.method == "POST" and request.POST.get("action") == "save_page_content":
            content_form = SitePageContentForm(
                request.POST,
                request.FILES,
                instance=page_content,
                page=selected_page,
            )
            if content_form.is_valid():
                saved_content = content_form.save(commit=False)
                saved_content.page = selected_page
                saved_content.save()
                messages.success(
                    request,
                    "Page content saved." if request.LANGUAGE_CODE == "en" else "Контент страницы сохранён.",
                )
                return redirect(f"{request.path}?page={selected_page}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_contact_requisites"
            and selected_page == SitePageSection.Page.CONTACTS
        ):
            contact_requisites_form = ContactRequisitesForm(
                request.POST,
                instance=contact_requisites_instance,
                prefix="contact-requisites",
            )
            if contact_requisites_form.is_valid():
                requisites = contact_requisites_form.save(commit=False)
                requisites.page = SitePageSection.Page.CONTACTS
                requisites.group = "requisites"
                requisites.display_order = 0
                requisites.save()
                messages.success(
                    request,
                    "Contact requisites saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Реквизиты сохранены.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.CONTACTS}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_home_about"
            and selected_page == SitePageSection.Page.HOME
        ):
            home_about_form = HomeAboutSectionForm(
                request.POST,
                request.FILES,
                instance=home_about_instance,
                secondary_instance=home_about_secondary,
            )
            if home_about_form.is_valid():
                with transaction.atomic():
                    home_about_form.save()
                messages.success(
                    request,
                    "Home about section saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Раздел «О компании» на главной странице сохранён.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.HOME}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_about_story"
            and selected_page == SitePageSection.Page.ABOUT
        ):
            about_story_form = AboutStorySectionForm(
                request.POST,
                request.FILES,
                instance=about_story_instance,
            )
            if about_story_form.is_valid():
                about_story_form.save()
                messages.success(
                    request,
                    "About story saved."
                    if request.LANGUAGE_CODE == "en"
                    else "История страницы «О нас» сохранена.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.ABOUT}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_about_stats"
            and selected_page == SitePageSection.Page.ABOUT
        ):
            AboutStatsFormSet = modelformset_factory(
                SitePageSection,
                form=AboutStatForm,
                extra=1,
            )
            about_stats_formset = AboutStatsFormSet(
                request.POST,
                queryset=about_stats_queryset,
                prefix="about-stats",
            )
            if about_stats_formset.is_valid():
                with transaction.atomic():
                    _save_site_page_section_formset(
                        about_stats_formset,
                        about_stats_queryset,
                        SitePageSection.Page.ABOUT,
                        "stats",
                    )
                messages.success(
                    request,
                    "About statistics saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Показатели раздела «О нас» сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.ABOUT}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_about_promises"
            and selected_page == SitePageSection.Page.ABOUT
        ):
            AboutPromisesFormSet = modelformset_factory(
                SitePageSection,
                form=AboutPromiseForm,
                extra=1,
            )
            about_promises_formset = AboutPromisesFormSet(
                request.POST,
                request.FILES,
                queryset=about_promises_queryset,
                prefix="promises",
            )
            if about_promises_formset.is_valid():
                with transaction.atomic():
                    _save_site_page_section_formset(
                        about_promises_formset,
                        about_promises_queryset,
                        SitePageSection.Page.ABOUT,
                        "promises",
                    )
                messages.success(
                    request,
                    "About principles saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Принципы страницы «О нас» сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.ABOUT}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_about_values"
            and selected_page == SitePageSection.Page.ABOUT
        ):
            AboutValuesFormSet = modelformset_factory(
                SitePageSection,
                form=AboutValueCardForm,
                extra=1,
            )
            about_values_formset = AboutValuesFormSet(
                request.POST,
                request.FILES,
                queryset=about_values_queryset,
                prefix="values",
            )
            about_values_heading_form = AboutValuesHeadingForm(
                request.POST,
                prefix="values-heading",
                instance=about_values_heading_instance,
            )
            if (
                about_values_formset.is_valid()
                and about_values_heading_form.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        about_values_formset,
                        about_values_queryset,
                        SitePageSection.Page.ABOUT,
                        "values",
                    )
                    heading_instance = (
                        SitePageSection.objects.filter(
                            page=SitePageSection.Page.ABOUT,
                            group="values",
                        )
                        .order_by("display_order", "pk")
                        .first()
                    )
                    if heading_instance is None:
                        heading_instance = SitePageSection(
                            page=SitePageSection.Page.ABOUT,
                            group="values",
                        )
                    for field_name, value in about_values_heading_form.cleaned_data.items():
                        setattr(heading_instance, field_name, value)
                    heading_instance.save()
                messages.success(
                    request,
                    "About values saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Ценности страницы «О нас» сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.ABOUT}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_faq_questions"
            and selected_page == SitePageSection.Page.FAQ
        ):
            FAQQuestionsFormSet = modelformset_factory(
                SitePageSection,
                form=FAQQuestionForm,
                extra=1,
                can_delete=True,
            )
            faq_questions_formset = FAQQuestionsFormSet(
                request.POST,
                queryset=faq_questions_queryset,
                prefix="faq-questions",
            )
            if faq_questions_formset.is_valid():
                with transaction.atomic():
                    questions = faq_questions_formset.save(commit=False)
                    for deleted_question in faq_questions_formset.deleted_objects:
                        deleted_question.delete()
                    _save_site_page_section_formset(
                        faq_questions_formset,
                        faq_questions_queryset,
                        SitePageSection.Page.FAQ,
                        "questions",
                        instances=questions,
                    )
                messages.success(
                    request,
                    "FAQ questions saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Вопросы и ответы сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.FAQ}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_catalog_promos"
            and selected_page == SitePageSection.Page.CATALOG
        ):
            CatalogPromoFormSet = modelformset_factory(
                SitePageSection,
                form=CatalogPromoCardForm,
                extra=1,
                can_delete=True,
            )
            catalog_promo_formset = CatalogPromoFormSet(
                request.POST,
                request.FILES,
                queryset=catalog_promos_queryset,
                prefix="catalog-promos",
            )
            if catalog_promo_formset.is_valid():
                with transaction.atomic():
                    promos = catalog_promo_formset.save(commit=False)
                    for deleted_promo in catalog_promo_formset.deleted_objects:
                        deleted_promo.delete()
                    _save_site_page_section_formset(
                        catalog_promo_formset,
                        catalog_promos_queryset,
                        SitePageSection.Page.CATALOG,
                        "promos",
                        instances=promos,
                    )
                messages.success(
                    request,
                    "Catalog promo cards saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Промо-карточки каталога сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.CATALOG}")
        elif (
            request.method == "POST"
            and request.POST.get("action")
            in {
                "save_packaging_options",
                "save_packaging_gifts",
                "save_packaging_extras",
            }
            and selected_page == SitePageSection.Page.PACKAGING
        ):
            group = {
                "save_packaging_options": "options",
                "save_packaging_gifts": "gifts",
                "save_packaging_extras": "extras",
            }[request.POST.get("action")]
            queryset, heading_instance = {
                "options": (
                    packaging_options_queryset,
                    packaging_options_heading_instance,
                ),
                "gifts": (
                    packaging_gifts_queryset,
                    packaging_gifts_heading_instance,
                ),
                "extras": (
                    packaging_extras_queryset,
                    packaging_extras_heading_instance,
                ),
            }[group]
            PackagingFormSet = modelformset_factory(
                SitePageSection,
                form=PackagingCardForm,
                extra=0,
                can_delete=True,
            )
            packaging_heading_form = BusinessClientsSectionTitleForm(
                request.POST,
                instance=heading_instance,
                prefix=f"packaging-{group}-heading",
            )
            packaging_formset = PackagingFormSet(
                request.POST,
                request.FILES,
                queryset=queryset,
                prefix=f"packaging-{group}",
            )
            if group == "options":
                packaging_options_heading_form = packaging_heading_form
                packaging_options_formset = packaging_formset
            elif group == "gifts":
                packaging_gifts_heading_form = packaging_heading_form
                packaging_gifts_formset = packaging_formset
            else:
                packaging_extras_heading_form = packaging_heading_form
                packaging_extras_formset = packaging_formset
            if packaging_heading_form.is_valid() and packaging_formset.is_valid():
                with transaction.atomic():
                    heading_form = packaging_heading_form.save(commit=False)
                    heading_form.page = SitePageSection.Page.PACKAGING
                    heading_form.group = group
                    if not heading_form.pk:
                        heading_form.display_order = 0
                    cards = packaging_formset.save(commit=False)
                    deleted_ids = [
                        card.pk for card in packaging_formset.deleted_objects
                    ]
                    existing_orders = list(
                        queryset.exclude(pk__in=deleted_ids).values_list(
                            "display_order",
                            flat=True,
                        )
                    )
                    next_order = max(existing_orders or [0]) + 1
                    for deleted_card in packaging_formset.deleted_objects:
                        if deleted_card.pk != heading_instance.pk:
                            deleted_card.delete()
                    for card in cards:
                        card.page = SitePageSection.Page.PACKAGING
                        card.group = group
                        if not card.pk:
                            card.display_order = next_order
                            next_order += 1
                        card.save()
                    if heading_form.pk:
                        heading_form.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                            )
                        )
                    else:
                        heading_form.save()
                    packaging_formset.save_m2m()
                message = (
                    {
                        "options": "Packaging options saved.",
                        "gifts": "Gift set packaging saved.",
                        "extras": "Additional packaging options saved.",
                    }[group]
                    if request.LANGUAGE_CODE == "en"
                    else {
                        "options": "Варианты упаковки сохранены.",
                        "gifts": "Упаковка для наборов сохранена.",
                        "extras": "Дополнительные варианты упаковки сохранены.",
                    }[group]
                )
                messages.success(request, message)
                return redirect(f"{request.path}?page={SitePageSection.Page.PACKAGING}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_delivery_methods"
            and selected_page == SitePageSection.Page.DELIVERY
        ):
            DeliveryMethodsFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryMethodsCardForm,
                extra=1,
            )
            delivery_methods_heading_form = DeliverySectionHeadingForm(
                request.POST,
                instance=delivery_methods_heading_instance,
                prefix="delivery-methods-heading",
            )
            delivery_methods_formset = DeliveryMethodsFormSet(
                request.POST,
                queryset=delivery_methods_queryset,
                prefix="delivery-methods",
            )
            if (
                delivery_methods_heading_form.is_valid()
                and delivery_methods_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        delivery_methods_formset,
                        delivery_methods_queryset,
                        SitePageSection.Page.DELIVERY,
                        "methods",
                    )
                    heading = delivery_methods_heading_form.save(commit=False)
                    heading.page = SitePageSection.Page.DELIVERY
                    heading.group = "methods"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Delivery methods saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Способы доставки сохранены.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.DELIVERY}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_delivery_pickup"
            and selected_page == SitePageSection.Page.DELIVERY
        ):
            DeliveryPickupFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryPickupDetailForm,
                extra=1,
            )
            delivery_pickup_heading_form = DeliveryPickupHeadingForm(
                request.POST,
                instance=delivery_pickup_heading_instance,
                prefix="delivery-pickup-heading",
            )
            delivery_pickup_formset = DeliveryPickupFormSet(
                request.POST,
                queryset=delivery_pickup_items_queryset,
                prefix="delivery-pickup",
            )
            if (
                delivery_pickup_heading_form.is_valid()
                and delivery_pickup_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        delivery_pickup_formset,
                        delivery_pickup_items_queryset,
                        SitePageSection.Page.DELIVERY,
                        "pickup",
                    )
                    heading = delivery_pickup_heading_form.save(commit=False)
                    heading.page = SitePageSection.Page.DELIVERY
                    heading.group = "pickup"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                                "value",
                                "value_en",
                                "url",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Pickup information saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Информация о самовывозе сохранена.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.DELIVERY}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_delivery_help"
            and selected_page == SitePageSection.Page.DELIVERY
        ):
            DeliveryHelpFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryHelpCardForm,
                extra=1,
            )
            delivery_help_heading_form = DeliverySectionHeadingForm(
                request.POST,
                instance=delivery_help_heading_instance,
                prefix="delivery-help-heading",
            )
            delivery_help_formset = DeliveryHelpFormSet(
                request.POST,
                request.FILES,
                queryset=delivery_help_queryset,
                prefix="delivery-help",
            )
            if (
                delivery_help_heading_form.is_valid()
                and delivery_help_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        delivery_help_formset,
                        delivery_help_queryset,
                        SitePageSection.Page.DELIVERY,
                        "notes",
                    )
                    heading = delivery_help_heading_form.save(commit=False)
                    heading.page = SitePageSection.Page.DELIVERY
                    heading.group = "notes"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Delivery help information saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Полезная информация о доставке сохранена.",
                )
                return redirect(f"{request.path}?page={SitePageSection.Page.DELIVERY}")
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_partnership_directions"
            and selected_page == SitePageSection.Page.PARTNERSHIP
        ):
            PartnershipDirectionsFormSet = modelformset_factory(
                SitePageSection,
                form=PartnershipDirectionForm,
                extra=0,
                can_delete=True,
            )
            partnership_directions_heading_form = (
                BusinessClientsSectionHeadingForm(
                    request.POST,
                    instance=partnership_directions_heading_instance,
                    prefix="partnership-directions-heading",
                )
            )
            partnership_directions_formset = PartnershipDirectionsFormSet(
                request.POST,
                request.FILES,
                queryset=partnership_directions_queryset,
                prefix="partnership-directions",
            )
            if (
                partnership_directions_heading_form.is_valid()
                and partnership_directions_formset.is_valid()
            ):
                with transaction.atomic():
                    directions = partnership_directions_formset.save(commit=False)
                    for deleted_direction in partnership_directions_formset.deleted_objects:
                        deleted_direction.delete()
                    next_display_order = max(
                        (
                            direction.display_order
                            for direction in partnership_directions_queryset
                        ),
                        default=-1,
                    ) + 1
                    for direction in directions:
                        direction.page = SitePageSection.Page.PARTNERSHIP
                        direction.group = "directions"
                        if not direction.pk:
                            direction.display_order = next_display_order
                            next_display_order += 1
                        direction.save()
                    heading = partnership_directions_heading_form.save(
                        commit=False
                    )
                    heading.page = SitePageSection.Page.PARTNERSHIP
                    heading.group = "directions"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Partnership directions saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Направления сотрудничества сохранены.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.PARTNERSHIP}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_partnership_success"
            and selected_page == SitePageSection.Page.PARTNERSHIP
        ):
            PartnershipSuccessFormSet = modelformset_factory(
                SitePageSection,
                form=PartnershipSuccessForm,
                extra=1,
            )
            partnership_success_heading_form = BusinessClientsSectionHeadingForm(
                request.POST,
                instance=partnership_success_heading_instance,
                prefix="partnership-success-heading",
            )
            partnership_success_formset = PartnershipSuccessFormSet(
                request.POST,
                queryset=partnership_success_queryset,
                prefix="partnership-success",
            )
            if (
                partnership_success_heading_form.is_valid()
                and partnership_success_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        partnership_success_formset,
                        partnership_success_queryset,
                        SitePageSection.Page.PARTNERSHIP,
                        "stats",
                    )
                    heading = partnership_success_heading_form.save(
                        commit=False
                    )
                    heading.page = SitePageSection.Page.PARTNERSHIP
                    heading.group = "stats"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Partnership success section saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Раздел об успехах сотрудничества сохранён.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.PARTNERSHIP}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_business_clients_steps"
            and selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        ):
            BusinessClientsStepsFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            business_clients_steps_heading_form = BusinessClientsSectionHeadingForm(
                request.POST,
                instance=business_clients_steps_heading_instance,
                prefix="steps-heading",
            )
            business_clients_steps_formset = BusinessClientsStepsFormSet(
                request.POST,
                queryset=business_clients_steps_queryset,
                prefix="steps",
            )
            if (
                business_clients_steps_heading_form.is_valid()
                and business_clients_steps_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        business_clients_steps_formset,
                        business_clients_steps_queryset,
                        SitePageSection.Page.BUSINESS_CLIENTS,
                        "steps",
                    )
                    heading = business_clients_steps_heading_form.save(commit=False)
                    heading.page = SitePageSection.Page.BUSINESS_CLIENTS
                    heading.group = "steps"
                    if heading.pk:
                        heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        heading.save()
                messages.success(
                    request,
                    "Business client process saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Раздел о порядке работы сохранён.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.BUSINESS_CLIENTS}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_business_clients_pricing"
            and selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        ):
            BusinessClientsPricingFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            BusinessClientsDeliveryFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            business_clients_payment_heading_form = BusinessClientsPaymentHeadingForm(
                request.POST,
                instance=business_clients_payment_heading_instance,
                prefix="payment-heading",
            )
            business_clients_payment_formset = BusinessClientsPricingFormSet(
                request.POST,
                queryset=business_clients_payment_queryset,
                prefix="payment",
            )
            business_clients_delivery_heading_form = BusinessClientsSectionTitleForm(
                request.POST,
                instance=business_clients_delivery_heading_instance,
                prefix="delivery-heading",
            )
            business_clients_delivery_formset = BusinessClientsDeliveryFormSet(
                request.POST,
                queryset=business_clients_delivery_queryset,
                prefix="delivery",
            )
            if (
                business_clients_payment_heading_form.is_valid()
                and business_clients_payment_formset.is_valid()
                and business_clients_delivery_heading_form.is_valid()
                and business_clients_delivery_formset.is_valid()
            ):
                with transaction.atomic():
                    _save_site_page_section_formset(
                        business_clients_payment_formset,
                        business_clients_payment_queryset,
                        SitePageSection.Page.BUSINESS_CLIENTS,
                        "payment",
                    )
                    _save_site_page_section_formset(
                        business_clients_delivery_formset,
                        business_clients_delivery_queryset,
                        SitePageSection.Page.BUSINESS_CLIENTS,
                        "delivery",
                    )
                    payment_heading = (
                        business_clients_payment_heading_form.save(commit=False)
                    )
                    payment_heading.page = SitePageSection.Page.BUSINESS_CLIENTS
                    payment_heading.group = "payment"
                    if payment_heading.pk:
                        payment_heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                            )
                        )
                    else:
                        payment_heading.save()
                    delivery_heading = (
                        business_clients_delivery_heading_form.save(commit=False)
                    )
                    delivery_heading.page = SitePageSection.Page.BUSINESS_CLIENTS
                    delivery_heading.group = "delivery"
                    if delivery_heading.pk:
                        delivery_heading.save(
                            update_fields=(
                                "page",
                                "group",
                                "section_title",
                                "section_title_en",
                                "section_description",
                                "section_description_en",
                            )
                        )
                    else:
                        delivery_heading.save()
                messages.success(
                    request,
                    "Business client payment and delivery saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Разделы оплаты и доставки сохранены.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.BUSINESS_CLIENTS}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_business_clients_calculator"
            and selected_page == SitePageSection.Page.BUSINESS_CLIENTS
        ):
            business_clients_calculator_form = BusinessClientsCalculatorForm(
                request.POST,
                request.FILES,
                instance=business_clients_calculator_instance,
                prefix="calculator",
            )
            if business_clients_calculator_form.is_valid():
                calculator = business_clients_calculator_form.save(commit=False)
                calculator.page = SitePageSection.Page.BUSINESS_CLIENTS
                calculator.group = "calculator"
                calculator.save()
                messages.success(
                    request,
                    "Business client calculator saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Раздел калькулятора заказа сохранён.",
                )
                return redirect(
                    f"{request.path}?page={SitePageSection.Page.BUSINESS_CLIENTS}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_contact_details"
            and selected_page == SiteContentBlock.Page.ALL
        ):
            contact_details_form = ContactDetailsForm(
                request.POST,
                contacts=contact_details_queryset,
            )
            if contact_details_form.is_valid():
                with transaction.atomic():
                    contact_details_form.save()
                messages.success(
                    request,
                    "Contact details saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Контактные данные сохранены.",
                )
                return redirect(
                    f"{request.path}?page={SiteContentBlock.Page.ALL}"
                )
        elif (
            request.method == "POST"
            and request.POST.get("action") == "save_business_clients_contacts"
            and selected_page == SiteContentBlock.Page.ALL
        ):
            business_clients_contact_form = ContactDetailsForm(
                request.POST,
                contacts=business_clients_contacts_queryset,
                page=SitePageSection.Page.BUSINESS_CLIENTS,
                group="contacts",
            )
            if business_clients_contact_form.is_valid():
                with transaction.atomic():
                    business_clients_contact_form.save()
                messages.success(
                    request,
                    "Corporate client contacts saved."
                    if request.LANGUAGE_CODE == "en"
                    else "Контакты для корпоративных клиентов сохранены.",
                )
                return redirect(f"{request.path}?page={SiteContentBlock.Page.ALL}")
        else:
            if selected_page == SiteContentBlock.Page.HOME:
                slide_queryset = HomeHeroSlide.objects.all()
                slide_count = slide_queryset.count()
                slide_initial = list(HOME_HERO_SLIDE_DEFAULTS[slide_count:])
                slide_initial.append(
                    {
                        "display_order": slide_count + len(slide_initial),
                        "is_active": False,
                    }
                )
                SlideFormSet = modelformset_factory(
                    HomeHeroSlide,
                    form=HomeHeroSlideForm,
                    formset=HomeHeroSlideBaseFormSet,
                    extra=max(0, len(HOME_HERO_SLIDE_DEFAULTS) - slide_count) + 1,
                )
                slide_formset = SlideFormSet(
                    queryset=slide_queryset,
                    initial=slide_initial,
                    prefix="slides",
                )
            elif selected_page in SitePageContent.Page.values:
                content_form = SitePageContentForm(
                    instance=page_content,
                    page=selected_page,
                )

    if selected_page == SitePageSection.Page.HOME and home_about_form is None:
        home_about_form = HomeAboutSectionForm(
            instance=home_about_instance,
            secondary_instance=home_about_secondary,
        )
    if (
        selected_page == SitePageSection.Page.CONTACTS
        and contact_requisites_form is None
    ):
        contact_requisites_form = ContactRequisitesForm(
            instance=contact_requisites_instance,
            prefix="contact-requisites",
        )
    if selected_page == SitePageSection.Page.ABOUT and about_story_form is None:
        about_story_form = AboutStorySectionForm(instance=about_story_instance)
    if selected_page == SitePageSection.Page.DELIVERY:
        if delivery_methods_heading_form is None:
            delivery_methods_heading_form = DeliverySectionHeadingForm(
                instance=delivery_methods_heading_instance,
                prefix="delivery-methods-heading",
            )
        if delivery_methods_formset is None:
            DeliveryMethodsFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryMethodsCardForm,
                extra=1,
            )
            delivery_methods_formset = DeliveryMethodsFormSet(
                queryset=delivery_methods_queryset,
                prefix="delivery-methods",
            )
        if delivery_pickup_heading_form is None:
            delivery_pickup_heading_form = DeliveryPickupHeadingForm(
                instance=delivery_pickup_heading_instance,
                prefix="delivery-pickup-heading",
            )
        if delivery_pickup_formset is None:
            DeliveryPickupFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryPickupDetailForm,
                extra=1,
            )
            delivery_pickup_formset = DeliveryPickupFormSet(
                queryset=delivery_pickup_items_queryset,
                prefix="delivery-pickup",
            )
        if delivery_help_heading_form is None:
            delivery_help_heading_form = DeliverySectionHeadingForm(
                instance=delivery_help_heading_instance,
                prefix="delivery-help-heading",
            )
        if delivery_help_formset is None:
            DeliveryHelpFormSet = modelformset_factory(
                SitePageSection,
                form=DeliveryHelpCardForm,
                extra=1,
            )
            delivery_help_formset = DeliveryHelpFormSet(
                queryset=delivery_help_queryset,
                prefix="delivery-help",
            )
    if selected_page == SitePageSection.Page.FAQ and faq_questions_formset is None:
        FAQQuestionsFormSet = modelformset_factory(
            SitePageSection,
            form=FAQQuestionForm,
            extra=1,
            can_delete=True,
        )
        faq_questions_formset = FAQQuestionsFormSet(
            queryset=faq_questions_queryset,
            initial=[{"display_order": faq_questions_queryset.count() + 1}],
            prefix="faq-questions",
        )
    if selected_page == SitePageSection.Page.PACKAGING:
        PackagingFormSet = modelformset_factory(
            SitePageSection,
            form=PackagingCardForm,
            extra=0,
            can_delete=True,
        )
        if packaging_options_heading_form is None:
            packaging_options_heading_form = BusinessClientsSectionTitleForm(
                instance=packaging_options_heading_instance,
                prefix="packaging-options-heading",
            )
        if packaging_options_formset is None:
            packaging_options_formset = PackagingFormSet(
                queryset=packaging_options_queryset,
                prefix="packaging-options",
            )
        if packaging_gifts_heading_form is None:
            packaging_gifts_heading_form = BusinessClientsSectionTitleForm(
                instance=packaging_gifts_heading_instance,
                prefix="packaging-gifts-heading",
            )
        if packaging_gifts_formset is None:
            packaging_gifts_formset = PackagingFormSet(
                queryset=packaging_gifts_queryset,
                prefix="packaging-gifts",
            )
        if packaging_extras_heading_form is None:
            packaging_extras_heading_form = BusinessClientsSectionTitleForm(
                instance=packaging_extras_heading_instance,
                prefix="packaging-extras-heading",
            )
        if packaging_extras_formset is None:
            packaging_extras_formset = PackagingFormSet(
                queryset=packaging_extras_queryset,
                prefix="packaging-extras",
            )

    if selected_page == SitePageSection.Page.CATALOG and catalog_promo_formset is None:
        CatalogPromoFormSet = modelformset_factory(
            SitePageSection,
            form=CatalogPromoCardForm,
            extra=1,
            can_delete=True,
        )
        catalog_promo_formset = CatalogPromoFormSet(
            queryset=catalog_promos_queryset,
            initial=[{"display_order": catalog_promos_queryset.count() + 1}],
            prefix="catalog-promos",
        )

    if selected_page == SitePageSection.Page.PARTNERSHIP:
        if partnership_directions_heading_form is None:
            partnership_directions_heading_form = (
                BusinessClientsSectionHeadingForm(
                    instance=partnership_directions_heading_instance,
                    prefix="partnership-directions-heading",
                )
            )
        if partnership_directions_formset is None:
            PartnershipDirectionsFormSet = modelformset_factory(
                SitePageSection,
                form=PartnershipDirectionForm,
                extra=0,
                can_delete=True,
            )
            partnership_directions_formset = PartnershipDirectionsFormSet(
                queryset=partnership_directions_queryset,
                prefix="partnership-directions",
            )
        if partnership_success_heading_form is None:
            partnership_success_heading_form = BusinessClientsSectionHeadingForm(
                instance=partnership_success_heading_instance,
                prefix="partnership-success-heading",
            )
        if partnership_success_formset is None:
            PartnershipSuccessFormSet = modelformset_factory(
                SitePageSection,
                form=PartnershipSuccessForm,
                extra=1,
            )
            partnership_success_formset = PartnershipSuccessFormSet(
                queryset=partnership_success_queryset,
                prefix="partnership-success",
            )
    if selected_page == SitePageSection.Page.BUSINESS_CLIENTS:
        if business_clients_steps_heading_form is None:
            business_clients_steps_heading_form = BusinessClientsSectionHeadingForm(
                instance=business_clients_steps_heading_instance,
                prefix="steps-heading",
            )
        if business_clients_steps_formset is None:
            BusinessClientsStepsFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            business_clients_steps_formset = BusinessClientsStepsFormSet(
                queryset=business_clients_steps_queryset,
                prefix="steps",
            )
        if business_clients_payment_heading_form is None:
            business_clients_payment_heading_form = BusinessClientsPaymentHeadingForm(
                instance=business_clients_payment_heading_instance,
                prefix="payment-heading",
            )
        if business_clients_payment_formset is None:
            BusinessClientsPricingFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            business_clients_payment_formset = BusinessClientsPricingFormSet(
                queryset=business_clients_payment_queryset,
                prefix="payment",
            )
        if business_clients_delivery_heading_form is None:
            business_clients_delivery_heading_form = (
                BusinessClientsSectionTitleForm(
                    instance=business_clients_delivery_heading_instance,
                    prefix="delivery-heading",
                )
            )
        if business_clients_delivery_formset is None:
            BusinessClientsDeliveryFormSet = modelformset_factory(
                SitePageSection,
                form=BusinessClientsCardForm,
                extra=1,
            )
            business_clients_delivery_formset = BusinessClientsDeliveryFormSet(
                queryset=business_clients_delivery_queryset,
                prefix="delivery",
            )
        if business_clients_calculator_form is None:
            business_clients_calculator_form = BusinessClientsCalculatorForm(
                instance=business_clients_calculator_instance,
                prefix="calculator",
            )

    if selected_page == SitePageSection.Page.ABOUT:
        if about_stats_formset is None:
            AboutStatsFormSet = modelformset_factory(
                SitePageSection,
                form=AboutStatForm,
                extra=1,
            )
            about_stats_formset = AboutStatsFormSet(
                queryset=about_stats_queryset,
                prefix="about-stats",
            )
        if about_promises_formset is None:
            AboutPromisesFormSet = modelformset_factory(
                SitePageSection,
                form=AboutPromiseForm,
                extra=1,
            )
            about_promises_formset = AboutPromisesFormSet(
                queryset=about_promises_queryset,
                prefix="promises",
            )
        if about_values_formset is None:
            AboutValuesFormSet = modelformset_factory(
                SitePageSection,
                form=AboutValueCardForm,
                extra=1,
            )
            about_values_formset = AboutValuesFormSet(
                queryset=about_values_queryset,
                prefix="values",
            )
        if about_values_heading_form is None:
            about_values_heading_form = AboutValuesHeadingForm(
                instance=about_values_heading_instance,
                prefix="values-heading",
            )
    if selected_page == SiteContentBlock.Page.ALL and contact_details_form is None:
        contact_details_form = ContactDetailsForm(
            contacts=contact_details_queryset,
        )
    if (
        selected_page == SiteContentBlock.Page.ALL
        and business_clients_contact_form is None
    ):
        business_clients_contact_form = ContactDetailsForm(
            contacts=business_clients_contacts_queryset,
            page=SitePageSection.Page.BUSINESS_CLIENTS,
            group="contacts",
        )

    page_form = SitePageContentForm(
        instance=page_content,
        page=selected_page if selected_page in SitePageContent.Page.values else SitePageContent.Page.CATALOG,
    ) if not block and selected_page in SitePageContent.Page.values else None
    if content_form is None:
        content_form = page_form

    page_selector = SiteContentBlockForm(initial={"page": selected_page})
    hidden_page_options = {
        SiteContentBlock.Page.CATEGORIES,
        SiteContentBlock.Page.CATEGORY,
        SiteContentBlock.Page.PRODUCT,
    }
    page_selector.fields["page"].choices = [
        (value, label)
        for value, label in page_selector.fields["page"].choices
        if value not in hidden_page_options
    ]

    return render(
        request,
        "core/site_content_manager.html",
        {
            "form": form,
            "page_form": content_form,
            "slide_formset": slide_formset,
            "home_about_form": home_about_form,
            "about_story_form": about_story_form,
            "about_stats_formset": about_stats_formset,
            "about_promises_formset": about_promises_formset,
            "about_values_formset": about_values_formset,
            "about_values_heading_form": about_values_heading_form,
            "contact_details_form": contact_details_form,
            "contact_requisites_form": contact_requisites_form,
            "delivery_methods_heading_form": delivery_methods_heading_form,
            "delivery_methods_formset": delivery_methods_formset,
            "delivery_pickup_heading_form": delivery_pickup_heading_form,
            "delivery_pickup_formset": delivery_pickup_formset,
            "delivery_help_heading_form": delivery_help_heading_form,
            "delivery_help_formset": delivery_help_formset,
            "faq_questions_formset": faq_questions_formset,
            "packaging_options_heading_form": packaging_options_heading_form,
            "packaging_options_formset": packaging_options_formset,
            "packaging_gifts_heading_form": packaging_gifts_heading_form,
            "packaging_gifts_formset": packaging_gifts_formset,
            "packaging_extras_heading_form": packaging_extras_heading_form,
            "packaging_extras_formset": packaging_extras_formset,
            "catalog_promo_formset": catalog_promo_formset,
            "business_clients_contact_form": business_clients_contact_form,
            "business_clients_steps_heading_form": business_clients_steps_heading_form,
            "business_clients_steps_formset": business_clients_steps_formset,
            "business_clients_payment_heading_form": business_clients_payment_heading_form,
            "business_clients_payment_formset": business_clients_payment_formset,
            "business_clients_delivery_heading_form": business_clients_delivery_heading_form,
            "business_clients_delivery_formset": business_clients_delivery_formset,
            "business_clients_calculator_form": business_clients_calculator_form,
            "partnership_directions_heading_form": partnership_directions_heading_form,
            "partnership_directions_formset": partnership_directions_formset,
            "partnership_success_heading_form": partnership_success_heading_form,
            "partnership_success_formset": partnership_success_formset,
            "editing_block": block,
            "selected_page": selected_page,
            "selected_page_is_dynamic": selected_page in {
                SiteContentBlock.Page.CATEGORY,
                SiteContentBlock.Page.PRODUCT,
            },
            "page_selector": page_selector,
        },
    )


ADMIN_SECTION_CONFIG = {
    "products": {
        "model": Product,
        "form": ProductEditorForm,
        "view_perm": "catalog.view_product",
        "add_perm": "catalog.add_product",
        "change_perm": "catalog.change_product",
        "delete_perm": "catalog.delete_product",
        "search_fields": ("name", "name_en", "category__name"),
        "title": ("Products", "Товары"),
        "add_title": ("Add a product", "Добавить товар"),
        "kind": "product",
    },
    "categories": {
        "model": Category,
        "form": CategoryEditorForm,
        "view_perm": "catalog.view_category",
        "add_perm": "catalog.add_category",
        "change_perm": "catalog.change_category",
        "search_fields": ("name", "name_en", "slug"),
        "title": ("Categories", "Категории"),
        "add_title": ("Add a category", "Добавить категорию"),
        "kind": "category",
    },
    "filters": {
        "model": ProductFilterOption,
        "form": ProductFilterOptionEditorForm,
        "view_perm": "catalog.view_productfilteroption",
        "add_perm": "catalog.add_productfilteroption",
        "change_perm": "catalog.change_productfilteroption",
        "delete_perm": "catalog.delete_productfilteroption",
        "search_fields": (
            "label",
            "label_en",
            "description",
            "description_en",
            "value",
        ),
        "title": ("Product filters", "Фильтры товаров"),
        "add_title": ("Add a filter option", "Добавить фильтр"),
        "kind": "filter",
    },
    "orders": {
        "model": Preorder,
        "view_perm": "core.view_preorder",
        "change_perm": "core.change_preorder",
        "search_fields": ("name", "email", "phone"),
        "title": ("Orders", "Заказы"),
        "kind": "order",
    },
    "customers": {
        "model": CustomerProfile,
        "view_perm": "user.view_customerprofile",
        "search_fields": (
            "user__username",
            "user__email",
            "inn",
        ),
        "title": ("Customers", "Клиенты"),
        "kind": "customer",
    },
    "messages": {
        "model": FeedbackSubmission,
        "view_perm": "core.view_feedbacksubmission",
        "change_perm": "core.change_feedbacksubmission",
        "delete_perm": "core.delete_feedbacksubmission",
        "search_fields": ("name", "email", "phone", "subject", "message"),
        "title": ("Customer messages", "Обращения клиентов"),
        "kind": "message",
    },
}


@_staff_or_superuser_required
@_superuser_admin_required
def admin_section(request, section, object_id=None, new=False):
    config = ADMIN_SECTION_CONFIG.get(section)
    if config is None:
        raise PermissionDenied

    user = request.user
    can_view = user.has_perm(config["view_perm"])
    can_add = bool(config.get("add_perm") and user.has_perm(config["add_perm"]))
    can_change = bool(
        config.get("change_perm") and user.has_perm(config["change_perm"])
    )
    if new and not can_add:
        raise PermissionDenied
    if not new and not can_view:
        raise PermissionDenied
    if object_id is not None and not can_change and section != "customers":
        raise PermissionDenied

    model = config["model"]
    instance = (
        get_object_or_404(model, pk=object_id)
        if object_id is not None
        else None
    )
    status_form = None
    if section in ("orders", "messages") and instance is not None:
        form_class = (
            AdminOrderStatusForm if section == "orders" else AdminFeedbackStatusForm
        )
        if request.method == "POST":
            if not can_change:
                raise PermissionDenied
            status_form = form_class(
                request.POST,
                language_code=request.LANGUAGE_CODE,
                initial={"status": instance.status},
            )
            if status_form.is_valid():
                instance.status = status_form.cleaned_data["status"]
                instance.save(update_fields=("status",))
                messages.success(
                    request,
                    "Status saved." if request.LANGUAGE_CODE == "en" else "Статус сохранён.",
                )
                return redirect("admin_section_edit", section=section, object_id=instance.pk)
        else:
            status_form = form_class(
                language_code=request.LANGUAGE_CODE,
                initial={"status": instance.status},
            )

    form_class = config.get("form")
    form = None
    if form_class and (new or instance is not None):
        if request.method == "POST":
            if not (can_add if new else can_change):
                raise PermissionDenied
            form = form_class(request.POST, request.FILES, instance=instance)
            if form.is_valid():
                saved = form.save()
                messages.success(
                    request,
                    "Changes saved." if request.LANGUAGE_CODE == "en" else "Изменения сохранены.",
                )
                if can_change:
                    return redirect(
                        "admin_section_edit",
                        section=section,
                        object_id=saved.pk,
                    )
                if can_view:
                    return redirect("admin_section", section=section)
                return redirect("admin_dashboard")
        else:
            form = form_class(instance=instance)

    items = model.objects.all()
    if section == "products":
        items = items.select_related("category")
    elif section == "customers":
        items = items.select_related("user")
    hidden_feedback = (
        section == "messages" and request.GET.get("hidden") == "1"
    )
    if section == "messages":
        items = items.filter(is_hidden=hidden_feedback)
    search_query = request.GET.get("q", "").strip()
    if search_query:
        from django.db.models import Q

        search = Q()
        for field in config["search_fields"]:
            search |= Q(**{f"{field}__icontains": search_query})
        items = items.filter(search)

    title_index = 0 if request.LANGUAGE_CODE == "en" else 1
    order_configuration = (
        _format_order_configuration(instance.configuration, request.LANGUAGE_CODE)
        if section == "orders" and instance is not None
        else ()
    )
    return render(
        request,
        "core/admin_section.html",
        {
            "section": section,
            "section_kind": config["kind"],
            "section_title": config["title"][title_index],
            "page_title": (
                config["add_title"][title_index]
                if new
                else str(instance) if instance is not None and form is not None
                else config["title"][title_index]
            ),
            "items": items,
            "search_query": search_query,
            "hidden_feedback": hidden_feedback,
            "form": form,
            "status_form": status_form,
            "order_configuration": order_configuration,
            "object": instance,
            "is_new": new,
            "can_add": can_add,
            "can_change": can_change,
            "can_delete": bool(
                config.get("delete_perm")
                and user.has_perm(config["delete_perm"])
            ),
            "messages": messages.get_messages(request),
        },
    )


@_staff_or_superuser_required
@_superuser_admin_required
@require_POST
def admin_section_delete(request, section, object_id):
    config = ADMIN_SECTION_CONFIG.get(section)
    if config is None or not config.get("delete_perm"):
        raise PermissionDenied
    if not request.user.has_perm(config["delete_perm"]):
        raise PermissionDenied

    instance = get_object_or_404(config["model"], pk=object_id)
    instance.delete()
    if section == "products":
        message = "Product deleted." if request.LANGUAGE_CODE == "en" else "Товар удалён."
    elif section == "filters":
        message = (
            "Filter parameter deleted."
            if request.LANGUAGE_CODE == "en"
            else "Параметр фильтра удалён."
        )
    else:
        message = "Feedback deleted." if request.LANGUAGE_CODE == "en" else "Обращение удалено."
    messages.success(request, message)
    if request.POST.get("return_to_manager") == "1" and section == "messages":
        return redirect("manager_dashboard")
    return redirect("admin_section", section=section)


@_staff_or_superuser_required
@_superuser_admin_required
@require_POST
def admin_section_visibility(request, section, object_id, action):
    config = ADMIN_SECTION_CONFIG.get(section)
    if (
        config is None
        or section != "messages"
        or action not in ("hide", "show")
    ):
        raise PermissionDenied
    if not request.user.has_perm(config["change_perm"]):
        raise PermissionDenied

    instance = get_object_or_404(config["model"], pk=object_id)
    instance.is_hidden = action == "hide"
    instance.save(update_fields=("is_hidden",))
    if action == "hide":
        message = "Feedback hidden." if request.LANGUAGE_CODE == "en" else "Обращение скрыто."
    else:
        message = "Feedback restored." if request.LANGUAGE_CODE == "en" else "Обращение возвращено."
    messages.success(request, message)
    if request.POST.get("return_to_manager") == "1":
        return redirect("manager_dashboard")
    return redirect("admin_section", section=section)


@_staff_or_superuser_required
def manager_dashboard(request):
    user = request.user
    can_manage_site_content = _can_manage_site_content(user)
    can_view_orders = user.has_perm("core.view_preorder")
    can_change_orders = user.has_perm("core.change_preorder")
    can_view_feedback = user.has_perm("core.view_feedbacksubmission")
    can_change_feedback = user.has_perm("core.change_feedbacksubmission")
    can_delete_feedback = user.has_perm("core.delete_feedbacksubmission")

    order_status_labels = {
        Preorder.Status.NEW: ("New", "Новый"),
        Preorder.Status.CONTACTED: ("Confirmed", "Подтверждён"),
        Preorder.Status.PRODUCTION: ("In production", "В производстве"),
        Preorder.Status.SHIPPING: ("On the way", "В пути"),
        Preorder.Status.COMPLETED: ("Delivered", "Доставлен"),
        Preorder.Status.CANCELLED: ("Cancelled", "Отменён"),
    }
    payment_status_labels = {
        Preorder.PaymentStatus.PENDING: ("Awaiting payment", "Ожидает оплаты"),
        Preorder.PaymentStatus.PAID: ("Paid", "Оплачено"),
    }
    orders = (
        list(Preorder.objects.prefetch_related("contracts").order_by("-created_at")[:12])
        if can_view_orders
        else []
    )
    status_label_index = 0 if request.LANGUAGE_CODE == "en" else 1
    for order in orders:
        order.manager_status_label = order_status_labels[order.status][status_label_index]
        order.manager_payment_status_label = payment_status_labels[
            order.payment_status
        ][status_label_index]
    order_counts = (
        {
            status: Preorder.objects.filter(status=status).count()
            for status, _ in Preorder.Status.choices
        }
        if can_view_orders
        else {}
    )
    feedback_source_labels = {
        FeedbackSubmission.Source.CONTACT: ("Contact button", "Кнопка «Связаться»"),
        FeedbackSubmission.Source.FEEDBACK: ("Feedback page", "Страница обратной связи"),
        FeedbackSubmission.Source.PARTNERSHIP: ("Partnership", "Партнёрство"),
        FeedbackSubmission.Source.BUSINESS_CLIENTS: (
            "Business clients",
            "Корпоративные клиенты",
        ),
        FeedbackSubmission.Source.OTHER: ("Other / older messages", "Другое / старые обращения"),
    }
    selected_feedback_source = request.GET.get("feedback_source", "")
    if selected_feedback_source not in feedback_source_labels:
        selected_feedback_source = ""
    feedback_queryset = FeedbackSubmission.objects.filter(is_hidden=False)
    if selected_feedback_source:
        feedback_queryset = feedback_queryset.filter(source=selected_feedback_source)
    feedback_items = (
        list(feedback_queryset.order_by("-created_at")[:6])
        if can_view_feedback
        else []
    )
    feedback_status_labels = {
        FeedbackSubmission.Status.NEW: ("New", "Новое"),
        FeedbackSubmission.Status.IN_PROGRESS: ("In progress", "В работе"),
        FeedbackSubmission.Status.RESOLVED: ("Resolved", "Решено"),
    }
    for item in feedback_items:
        item.manager_status_label = feedback_status_labels[item.status][status_label_index]
        item.manager_source_label = feedback_source_labels[item.source][status_label_index]
    return render(
        request,
        "core/manager_dashboard.html",
        {
            "can_view_orders": can_view_orders,
            "can_manage_site_content": can_manage_site_content,
            "can_change_orders": can_change_orders,
            "can_view_feedback": can_view_feedback,
            "can_change_feedback": can_change_feedback,
            "can_delete_feedback": can_delete_feedback,
            "orders": orders,
            "order_counts": order_counts,
            "order_status_choices": [
                (value, order_status_labels[value][0 if request.LANGUAGE_CODE == "en" else 1])
                for value, _ in Preorder.Status.choices
            ],
            "payment_status_choices": [
                (value, payment_status_labels[value][status_label_index])
                for value, _ in Preorder.PaymentStatus.choices
            ],
            "feedback_items": feedback_items,
            "feedback_source_choices": [
                (value, labels[status_label_index])
                for value, labels in feedback_source_labels.items()
            ],
            "selected_feedback_source": selected_feedback_source,
            "new_feedback_count": (
                FeedbackSubmission.objects.filter(
                    status=FeedbackSubmission.Status.NEW,
                    is_hidden=False,
                ).count()
                if can_view_feedback
                else 0
            ),
        },
    )


@_staff_or_superuser_required
def manager_order_contract_draft(request, order_id):
    if not request.user.has_perm("core.view_preorder"):
        raise PermissionDenied

    order = get_object_or_404(Preorder, pk=order_id)
    configuration = (
        order.configuration if isinstance(order.configuration, dict) else {}
    )
    english = request.LANGUAGE_CODE == "en"
    payment_status_labels = {
        Preorder.PaymentStatus.PENDING: "Awaiting payment" if english else "Ожидает оплаты",
        Preorder.PaymentStatus.PAID: "Paid" if english else "Оплачено",
    }
    return render(
        request,
        "core/order_contract_draft.html",
        {
            "order": order,
            "order_configuration": _format_order_configuration(
                configuration,
                request.LANGUAGE_CODE,
            ),
            "delivery_label": configuration.get(
                "delivery_label_en" if english else "delivery_label"
            )
            or dict(localized_choices(DELIVERY_CHOICES, "delivery")).get(
                configuration.get("delivery"),
                "—",
            ),
            "payment_label": dict(
                localized_choices(PAYMENT_CHOICES, "payment")
            ).get(configuration.get("payment"), "—"),
            "payment_status_label": payment_status_labels[order.payment_status],
        },
    )


@_staff_or_superuser_required
@require_POST
def manager_update_order_status(request, order_id):
    if not request.user.has_perms(("core.view_preorder", "core.change_preorder")):
        raise PermissionDenied
    order = get_object_or_404(Preorder, pk=order_id)
    status = request.POST.get("status")
    payment_status = request.POST.get("payment_status", order.payment_status)
    contract_files = request.FILES.getlist("contract")
    if "delivery_date" in request.POST:
        try:
            delivery_date = DateField(
                required=False,
                input_formats=["%Y-%m-%d"],
            ).clean(request.POST["delivery_date"])
        except ValidationError:
            message = (
                "Choose a valid delivery date."
                if request.LANGUAGE_CODE == "en"
                else "Выберите корректную дату доставки."
            )
            messages.error(request, message)
            return redirect("manager_dashboard")
    else:
        delivery_date = order.delivery_date

    if len(contract_files) > MAX_ATTACHMENT_COUNT:
        message = (
            f"You can upload no more than {MAX_ATTACHMENT_COUNT} contract PDFs at a time."
            if request.LANGUAGE_CODE == "en"
            else f"Можно загрузить не более {MAX_ATTACHMENT_COUNT} договоров за раз."
        )
        messages.error(request, message)
    elif status not in dict(Preorder.Status.choices):
        message = (
            "Choose a valid order status."
            if request.LANGUAGE_CODE == "en"
            else "Выберите допустимый статус заказа."
        )
        messages.error(request, message)
    elif payment_status not in dict(Preorder.PaymentStatus.choices):
        message = (
            "Choose a valid payment status."
            if request.LANGUAGE_CODE == "en"
            else "Выберите допустимый статус оплаты."
        )
        messages.error(request, message)
    elif contract_files and payment_status != Preorder.PaymentStatus.PAID:
        message = (
            "Mark the order as paid before uploading the contract."
            if request.LANGUAGE_CODE == "en"
            else "Сначала отметьте заказ как оплаченный, затем загрузите договор."
        )
        messages.error(request, message)
    elif contract_files:
        try:
            for contract_file in contract_files:
                try:
                    FileExtensionValidator(["pdf"])(contract_file)
                except ValidationError:
                    message = (
                        "Upload all contracts as PDF files."
                        if request.LANGUAGE_CODE == "en"
                        else "Загрузите все договоры в формате PDF."
                    )
                    raise ValidationError(message) from None
                if contract_file.size > MAX_ATTACHMENT_SIZE:
                    message = (
                        "Each contract PDF must be no larger than 10 MB."
                        if request.LANGUAGE_CODE == "en"
                        else "Размер каждого договора не должен превышать 10 МБ."
                    )
                    raise ValidationError(message)
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            with transaction.atomic():
                order.status = status
                order.payment_status = payment_status
                order.delivery_date = delivery_date
                order.save(update_fields=("status", "payment_status", "delivery_date"))
                PreorderContract.objects.bulk_create(
                    PreorderContract(preorder=order, file=contract_file)
                    for contract_file in contract_files
                )
            message = (
                f"Order #{order.pk} updated with {len(contract_files)} contract file(s)."
                if request.LANGUAGE_CODE == "en"
                else f"Заказ №{order.pk} обновлён, загружено договоров: {len(contract_files)}."
            )
            messages.success(request, message)
    else:
        order.status = status
        order.payment_status = payment_status
        order.delivery_date = delivery_date
        order.save(update_fields=("status", "payment_status", "delivery_date"))
        message = (
            f"Order #{order.pk} updated."
            if request.LANGUAGE_CODE == "en"
            else f"Заказ №{order.pk} обновлён."
        )
        messages.success(request, message)
    return redirect("manager_dashboard")


@cache_public_page
def home(request):
    calculator_settings = CalculatorSettings.objects.order_by(
        "-updated_at", "-pk"
    ).first()
    calculator_pricing = normalize_calculator_pricing(
        calculator_settings.pricing if calculator_settings else None
    )
    calculator_options = localized_calculator_options(calculator_pricing)
    option_settings = {
        (option_setting.option_group, option_setting.option_value): option_setting
        for option_setting in (
            calculator_settings.option_images.all()
            if calculator_settings
            else ()
        )
    }
    english = request.LANGUAGE_CODE.startswith("en")
    for group in ("flavors", "shapes", "coatings", "packaging"):
        localized_options = []
        for option in calculator_options[group]:
            option_setting = option_settings.get((group, option["value"]))
            label_ru = option["label_ru"]
            label_en = option["label_en"]
            if option_setting:
                label_ru = option_setting.label or label_ru
                label_en = option_setting.label_en or label_en
            localized_options.append(
                {
                    **option,
                    "label": label_en if english else label_ru,
                    "label_ru": label_ru,
                    "label_en": label_en,
                    "image_url": (
                        option_setting.image.url
                        if option_setting and option_setting.image
                        else ""
                    ),
                }
            )
        calculator_options[group] = tuple(localized_options)
    product_image_urls = {
        product_image.product_value: product_image.image.url
        for product_image in (
            calculator_settings.product_images.all()
            if calculator_settings
            else ()
        )
    }
    localized_products = []
    for product in calculator_options["products"]:
        localized_groups = []
        for group in product["modifier_groups"]:
            group_options = []
            for option in group["options"]:
                option_setting = option_settings.get(
                    (group["value"], option["value"])
                )
                label_ru = option["label_ru"]
                label_en = option["label_en"]
                if option_setting:
                    label_ru = option_setting.label or label_ru
                    label_en = option_setting.label_en or label_en
                group_options.append(
                    {
                        **option,
                        "label": label_en if english else label_ru,
                        "label_ru": label_ru,
                        "label_en": label_en,
                        "image_url": (
                            option_setting.image.url
                            if option_setting and option_setting.image
                            else ""
                        ),
                    }
                )
            localized_groups.append({**group, "options": group_options})
        localized_products.append(
            {
                **product,
                "modifier_groups": localized_groups,
                "image_url": product_image_urls.get(product["value"], ""),
            }
        )
    calculator_options["products"] = tuple(localized_products)
    initial_quote = calculate_quote(
        {
            "product": calculator_options["products"][0]["value"],
            "quantity": 100,
            "size": calculator_options["products"][0]["sizes"][0]["value"],
            "modifiers": {
                group["value"]: group["options"][0]["value"]
                for group in calculator_options["products"][0]["modifier_groups"]
            },
            "delivery": calculator_options["deliveries"][0]["value"],
            "payment": calculator_options["payments"][0]["value"],
        },
        calculator_pricing,
    )
    preorder_form = PreorderForm(
        request.POST or None,
        request.FILES or None,
        product_choices=tuple(
            (option["value"], option["label"])
            for option in calculator_options["products"]
        ),
        option_choices={
            group: tuple(
                (option["value"], option["label"])
                for option in calculator_options[group]
            )
            for group in ("flavors", "shapes", "coatings", "packaging", "deliveries")
        },
        pricing=calculator_pricing,
    )
    if request.method == "POST" and preorder_form.is_valid():
        configuration = {
            field: preorder_form.cleaned_data[field]
            for field in (
                "product",
                "flavor",
                "quantity",
                "size",
                "shape",
                "coating",
                "packaging",
                "delivery",
                "payment",
            )
        }
        configuration["modifiers"] = preorder_form.cleaned_data["modifiers"]
        selected_delivery = next(
            option
            for option in calculator_options["deliveries"]
            if option["value"] == configuration["delivery"]
        )
        configuration["delivery_label"] = selected_delivery["label_ru"]
        configuration["delivery_label_en"] = selected_delivery["label_en"]
        selected_product = next(
            option
            for option in calculator_options["products"]
            if option["value"] == configuration["product"]
        )
        configuration["product_name"] = selected_product["label"]
        modifier_selections = []
        for field, group in (
            ("flavor", "flavors"),
            ("shape", "shapes"),
            ("coating", "coatings"),
            ("packaging", "packaging"),
        ):
            selected_group = next(
                (
                    option_group
                    for option_group in selected_product["modifier_groups"]
                    if option_group["value"] == group
                ),
                None,
            )
            if selected_group is None:
                continue
            selected_value = configuration["modifiers"].get(group)
            selected_option = next(
                option
                for option in selected_group["options"]
                if option["value"] == selected_value
            )
            configuration[field] = selected_value
            configuration[f"{field}_label"] = selected_option["label"]
            configuration[f"{field}_label_en"] = selected_option["label_en"]
        for selected_group in selected_product["modifier_groups"]:
            selected_value = configuration["modifiers"][selected_group["value"]]
            selected_option = next(
                option
                for option in selected_group["options"]
                if option["value"] == selected_value
            )
            modifier_selections.append(
                {
                    "group": selected_group["label_ru"],
                    "group_en": selected_group["label_en"],
                    "option": selected_option["label_ru"],
                    "option_en": selected_option["label_en"],
                }
            )
        configuration["modifier_selections"] = modifier_selections
        quote = calculate_quote(configuration, calculator_pricing)
        configuration["estimated_lead_time_days"] = quote["lead_time_days"]
        with transaction.atomic():
            preorder = Preorder.objects.create(
                user=request.user if request.user.is_authenticated else None,
                name=preorder_form.cleaned_data["name"],
                email=preorder_form.cleaned_data["email"],
                phone=preorder_form.cleaned_data["phone"],
                delivery_date=preorder_form.cleaned_data["delivery_date"],
                address=preorder_form.cleaned_data["address"],
                comment=preorder_form.cleaned_data["comment"],
                configuration=configuration,
                unit_price=quote["unit_price"],
                discount_percent=quote["discount_percent"],
                delivery_cost=quote["delivery_cost"],
                total_price=quote["total_price"],
                consent_given=True,
            )
            PreorderAttachment.objects.bulk_create(
                PreorderAttachment(preorder=preorder, file=file)
                for file in preorder_form.cleaned_data["attachments"]
            )
        send_order_confirmation_email(preorder, request.LANGUAGE_CODE)
        if request.LANGUAGE_CODE == "en":
            messages.success(request, "Your pre-order has been sent. We will be in touch.")
        else:
            messages.success(request, "Предзаказ отправлен. Мы свяжемся с вами.")
        return redirect("/#calculator")

    context = {
        "categories": Category.objects.filter(is_active=True),
        "popular_products": Product.objects.filter(
            is_active=True,
            is_featured=True,
            category__is_active=True,
        ).select_related("category")[:8],
        "showcase_products": Product.objects.filter(
            is_active=True,
            category__is_active=True,
        )
        .select_related("category")
        .order_by("-is_featured", "display_order", "name")[:9],
        "preorder_form": preorder_form,
        "calculator_options": calculator_options,
        "calculator_pricing": calculator_pricing,
        "calculator_initial_quote": initial_quote,
        "home_faq_sections": SitePageSection.objects.filter(
            page=SitePageSection.Page.FAQ,
            group="questions",
            is_active=True,
        ),
        "faq_items": _get_faq_items(request),
    }
    return render(request, "core/home.html", context)


@cache_public_page
def about(request):
    return render(request, "core/about.html")


@cache_public_page
def corporate(request):
    return render(request, "core/corporate.html")


@cache_public_page
def business_clients(request):
    return render(request, "core/business_clients.html")


@cache_public_page
def contacts(request):
    return render(request, "core/contacts.html")


LEGAL_DOCUMENTS = {
    "privacy_policy": {
        "title": "Политика обработки персональных данных",
        "template": "core/legal/privacy_policy.html",
    },
    "personal_data_consent": {
        "title": "Согласие на обработку персональных данных",
        "template": "core/legal/personal_data_consent.html",
    },
    "terms": {
        "title": "Пользовательское соглашение",
        "template": "core/legal/terms.html",
    },
    "public_offer": {
        "title": "Публичная оферта",
        "template": "core/legal/public_offer.html",
    },
}


@cache_public_page
def legal_document(request, document):
    legal_document = LEGAL_DOCUMENTS.get(document)
    if legal_document is None:
        raise Http404
    return render(
        request,
        legal_document["template"],
        {"legal_title": legal_document["title"]},
    )


@cache_public_page
def feedback(request):
    form = FeedbackForm(request.POST or None)
    if request.method == "POST":
        if form.is_valid():
            FeedbackSubmission.objects.create(
                **form.cleaned_data,
                source=FeedbackSubmission.Source.FEEDBACK,
            )
            message = (
                "Thank you! We have received your message and will reply by email."
                if request.LANGUAGE_CODE == "en"
                else "Спасибо! Ваше обращение принято. Мы свяжемся с вами по электронной почте."
            )
            messages.success(request, message)
            return redirect("feedback")
        message = (
            "Please check the form and correct the marked errors."
            if request.LANGUAGE_CODE == "en"
            else "Проверьте форму и исправьте отмеченные ошибки."
        )
        messages.error(request, message)
    return render(request, "core/feedback.html", {"form": form})


@require_POST
def quick_feedback(request):
    source = request.POST.get("source", FeedbackSubmission.Source.CONTACT)
    if source not in FeedbackSubmission.Source.values:
        return JsonResponse(
            {
                "message": (
                    "This message source is not valid."
                    if request.LANGUAGE_CODE == "en"
                    else "Указан неверный источник обращения."
                ),
                "errors": {},
            },
            status=400,
        )

    form = FeedbackForm(request.POST)
    if not form.is_valid():
        return JsonResponse(
            {
                "message": (
                    "Please check the form and correct the marked errors."
                    if request.LANGUAGE_CODE == "en"
                    else "Проверьте форму и исправьте отмеченные ошибки."
                ),
                "errors": {
                    field_name: [str(error) for error in errors]
                    for field_name, errors in form.errors.items()
                },
            },
            status=400,
        )

    FeedbackSubmission.objects.create(**form.cleaned_data, source=source)
    return JsonResponse(
        {
            "message": (
                "Thank you! We have received your message and will reply by email."
                if request.LANGUAGE_CODE == "en"
                else "Спасибо! Ваше обращение принято. Мы свяжемся с вами по электронной почте."
            )
        }
    )


@cache_public_page
def delivery(request):
    return render(request, "core/delivery.html")


@cache_public_page
def packaging(request):
    return render(request, "core/packaging.html")


def _get_faq_items(request):
    faq_items = [
        {
            "number": "01",
            "question": "What products can you make to order?",
            "answer": "We create custom sweet sets, gift boxes, branded sets with logos, and seasonal desserts for events. We tailor the flavor, design, and packaging to each order.",
        },
        {
            "number": "02",
            "question": "Can you add a logo or custom design?",
            "answer": "Yes. We personalize corporate and private orders with logos, brand colors, and packaging designed to match your style.",
        },
        {
            "number": "03",
            "question": "What is the minimum order quantity?",
            "answer": "The minimum quantity depends on the product and personalization. We are happy to discuss options for smaller gift sets and custom products.",
        },
        {
            "number": "04",
            "question": "How long does production take?",
            "answer": "Timing depends on order size, design complexity, and our current production schedule. We confirm a timeline when approving the design and set contents.",
        },
        {
            "number": "05",
            "question": "What packaging options are available?",
            "answer": "We offer classic boxes, gift sets, ribbons, wrapping paper, kraft baskets, and custom packaging for your event or brand.",
        },
        {
            "number": "06",
            "question": "Do you deliver?",
            "answer": "Yes. We deliver in Moscow, the Moscow region, and other regions of Russia. We can help choose a convenient delivery method and confirm timing and cost.",
        },
        {
            "number": "07",
            "question": "Which payment methods do you accept?",
            "answer": "You can pay by bank card, bank transfer, or electronic payment. Payment terms for corporate orders can be agreed with our manager.",
        },
        {
            "number": "08",
            "question": "Can I order a sample?",
            "answer": "Yes. For large and corporate orders, we can prepare a sample or trial set so you can review the quality, flavor, and design before production.",
        },
    ] if request.LANGUAGE_CODE == "en" else [
        {
            "number": "01",
            "question": "Какие изделия вы изготавливаете на заказ?",
            "answer": "Мы создаём индивидуальные сладкие наборы, подарочные коробки, фирменные наборы с логотипом и сезонные десерты для мероприятий. В каждом заказе учитываем вкус, оформление и формат упаковки.",
        },
        {
            "number": "02",
            "question": "Можно ли нанести логотип или индивидуальный дизайн?",
            "answer": "Да. Мы делаем персонализацию под брендинг, корпоративные подарки и частные заказы: наносим логотип, добавляем фирменные цвета и оформляем упаковку в вашем стиле.",
        },
        {
            "number": "03",
            "question": "Какой минимальный тираж?",
            "answer": "Минимальный тираж зависит от формата изделия и типа персонализации. Для небольших подарочных наборов и изделий на заказ мы готовы обсуждать индивидуальные условия.",
        },
        {
            "number": "04",
            "question": "Какие сроки изготовления?",
            "answer": "Сроки зависят от объёма заказа, сложности оформления и текущей загрузки производства. Обычно обсуждаем сроки на этапе согласования макета и состава набора.",
        },
        {
            "number": "05",
            "question": "Какие варианты упаковки доступны?",
            "answer": "У нас есть классическая коробочная упаковка, подарочные наборы, ленты, бумага, крафтовые корзины и индивидуальная упаковка под событие или фирменный стиль.",
        },
        {
            "number": "06",
            "question": "Осуществляете ли доставку?",
            "answer": "Да, мы доставляем заказы по Москве, Московской области и в другие регионы России. Подберём удобный способ доставки и расскажем о сроках и стоимости.",
        },
        {
            "number": "07",
            "question": "Какие способы оплаты?",
            "answer": "Оплата возможна банковской картой, переводом по реквизитам, через электронные платежи и по предварительному согласованию с менеджером для корпоративных заказов.",
        },
        {
            "number": "08",
            "question": "Можно ли заказать образец?",
            "answer": "Да. Для крупных и корпоративных заказов мы можем подготовить образец или пробный набор, чтобы вы могли оценить качество, вкус и оформление до запуска тиража.",
        },
    ]
    return faq_items


@cache_public_page
def faq(request):
    return render(
        request,
        "core/faq.html",
        {"faq_items": _get_faq_items(request)},
    )
