from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, F, Q
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import get_language
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.cache import cache_public_page
from core.calculator import DELIVERY_COSTS
from core.email_utils import send_order_confirmation_email
from core.models import Preorder, PreorderAttachment
from user.models import CustomerDeliveryAddress, CustomerProfile

from .cart_forms import (
    COATING_OPTIONS,
    DOUGH_OPTIONS,
    PACKAGING_OPTIONS,
    SIZE_OPTIONS,
    CartCheckoutForm,
    CartItemForm,
    localized_cart_options,
)
from .favorites import get_favorite_ids
from .forms import CatalogFilterForm
from .models import Category, Product, ProductFilterOption

CART_SESSION_KEY = "cart"
DEFAULT_PRODUCT_PRICE = Decimal("1490")
PRODUCTS_PER_PAGE = 12


def _paginate_products(request, products):
    page_obj = Paginator(products, PRODUCTS_PER_PAGE).get_page(
        request.GET.get("page")
    )
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return page_obj, query_params.urlencode()


def _session_cart(request):
    cart = request.session.get(CART_SESSION_KEY, {})
    return cart if isinstance(cart, dict) else {}


def _item_id(product_id, configuration):
    return ":".join(
        (
            str(product_id),
            configuration["size"],
            configuration["coating"],
            configuration["dough"],
            configuration["packaging"],
        )
    )


def _cart_items(request):
    cart = _session_cart(request)
    items = []
    stale_ids = []
    validated_entries = []
    product_ids = set()
    labels = {
        "coating": dict(localized_cart_options(COATING_OPTIONS, "coating")),
        "dough": dict(localized_cart_options(DOUGH_OPTIONS, "dough")),
        "packaging": dict(localized_cart_options(PACKAGING_OPTIONS, "packaging")),
    }

    for item_id, item in cart.items():
        try:
            product_id = int(item["product_id"])
            form = CartItemForm(data=item)
            if not form.is_valid():
                stale_ids.append(item_id)
                continue
        except (KeyError, TypeError, ValueError):
            stale_ids.append(item_id)
            continue
        validated_entries.append((item_id, product_id, form))
        product_ids.add(product_id)

    products = Product.objects.filter(
        pk__in=product_ids,
        is_active=True,
        category__is_active=True,
    ).select_related("category")
    products_by_id = {product.pk: product for product in products}

    for item_id, product_id, form in validated_entries:
        product = products_by_id.get(product_id)
        if product is None:
            stale_ids.append(item_id)
            continue
        quantity = form.cleaned_data["quantity"]
        size = form.cleaned_data["size"]
        base_price = product.price or DEFAULT_PRODUCT_PRICE
        unit_price = (base_price * Decimal(size) ** 2 / Decimal("64")).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP
        )
        items.append(
            {
                "item_id": item_id,
                "product": product,
                "quantity": quantity,
                "size": size,
                "coating": form.cleaned_data["coating"],
                "dough": form.cleaned_data["dough"],
                "packaging": form.cleaned_data["packaging"],
                "coating_label": labels["coating"][form.cleaned_data["coating"]],
                "dough_label": labels["dough"][form.cleaned_data["dough"]],
                "packaging_label": labels["packaging"][form.cleaned_data["packaging"]],
                "unit_price": unit_price,
                "line_total": unit_price * quantity,
            }
        )

    if stale_ids:
        for item_id in stale_ids:
            cart.pop(item_id, None)
        request.session[CART_SESSION_KEY] = cart
    return items


def _cart_context(request, form=None):
    items = _cart_items(request)
    item_count = sum(item["quantity"] for item in items)
    subtotal = sum((item["line_total"] for item in items), Decimal("0"))
    delivery = form["delivery"].value() if form and form.is_bound else "moscow"
    delivery_cost = DELIVERY_COSTS.get(delivery, DELIVERY_COSTS["moscow"])
    initial = {"delivery": "moscow", "payment": "card"}
    if request.user.is_authenticated:
        profile = CustomerProfile.objects.filter(user=request.user).first()
        saved_address = (
            CustomerDeliveryAddress.objects.filter(
                profile=profile,
                is_default=True,
            )
            .values_list("delivery_address", flat=True)
            .first()
            if profile
            else ""
        )
        initial.update(
            name=request.user.get_full_name(),
            phone=profile.phone if profile else "",
            email=request.user.email,
            address=saved_address or (profile.delivery_address if profile else ""),
        )

    return {
        "items": items,
        "item_count": item_count,
        "subtotal": subtotal,
        "delivery_cost": delivery_cost,
        "total": subtotal + delivery_cost,
        "form": form or CartCheckoutForm(initial=initial),
        "size_options": SIZE_OPTIONS,
        "coating_options": COATING_OPTIONS,
        "dough_options": DOUGH_OPTIONS,
        "packaging_options": PACKAGING_OPTIONS,
        "delivery_options": tuple(
            (value, label, DELIVERY_COSTS[value])
            for value, label in (form or CartCheckoutForm()).fields["delivery"].choices
        ),
    }


def cart(request):
    if request.method == "POST":
        context = _cart_context(request)
        if not context["items"]:
            messages.error(request, "Корзина пуста.")
            return redirect("catalog:cart")
        if not request.user.is_authenticated:
            return redirect(
                f"{reverse('accounts:register')}?next={reverse('catalog:cart')}"
            )
        form = CartCheckoutForm(request.POST, request.FILES)
        context = _cart_context(request, form)
        if form.is_valid():
            subtotal = context["subtotal"]
            delivery_cost = DELIVERY_COSTS[form.cleaned_data["delivery"]]
            configuration = {
                "items": [
                    {
                        "product_id": item["product"].pk,
                        "name": item["product"].localized_name,
                        "quantity": item["quantity"],
                        "size": item["size"],
                        "coating": item["coating"],
                        "dough": item["dough"],
                        "packaging": item["packaging"],
                        "unit_price": str(item["unit_price"]),
                    }
                    for item in context["items"]
                ],
                "delivery": form.cleaned_data["delivery"],
                "payment": form.cleaned_data["payment"],
            }
            total_quantity = context["item_count"]
            unit_price = (subtotal / total_quantity).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            with transaction.atomic():
                preorder = Preorder.objects.create(
                    user=request.user if request.user.is_authenticated else None,
                    name=form.cleaned_data["name"],
                    email=form.cleaned_data["email"],
                    phone=form.cleaned_data["phone"],
                    address=form.cleaned_data["address"],
                    comment=form.cleaned_data["comment"],
                    configuration=configuration,
                    unit_price=unit_price,
                    discount_percent=0,
                    delivery_cost=delivery_cost,
                    total_price=subtotal + delivery_cost,
                    consent_given=True,
                )
                PreorderAttachment.objects.bulk_create(
                    PreorderAttachment(preorder=preorder, file=file)
                    for file in form.cleaned_data["attachments"]
                )
                if request.user.is_authenticated and form.cleaned_data["address"]:
                    profile, _ = CustomerProfile.objects.get_or_create(user=request.user)
                    address, _ = CustomerDeliveryAddress.objects.get_or_create(
                        profile=profile,
                        delivery_address=form.cleaned_data["address"],
                    )
                    CustomerDeliveryAddress.objects.filter(
                        profile=profile,
                        is_default=True,
                    ).exclude(pk=address.pk).update(is_default=False)
                    if not address.is_default:
                        address.is_default = True
                        address.save(update_fields=("is_default",))
                    if profile.delivery_address != address.delivery_address:
                        profile.delivery_address = address.delivery_address
                        profile.save(update_fields=("delivery_address",))
            send_order_confirmation_email(preorder, request.LANGUAGE_CODE)
            request.session.pop(CART_SESSION_KEY, None)
            request.session["order_confirmation_id"] = preorder.pk
            if request.user.is_authenticated:
                return redirect("accounts:order_detail", order_id=preorder.pk)
            return redirect("catalog:cart")
    else:
        form = None
    return render(request, "catalog/cart.html", _cart_context(request, form))


@require_POST
def add_to_cart(request, product_id):
    product = get_object_or_404(
        Product,
        pk=product_id,
        is_active=True,
        category__is_active=True,
    )
    form = CartItemForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Не удалось добавить товар: проверьте выбранные параметры.")
        return redirect("catalog:category_list")

    configuration = form.cleaned_data
    item_id = _item_id(product.pk, configuration)
    cart = _session_cart(request)
    existing_item = cart.get(item_id)
    current_quantity = (
        existing_item.get("quantity", 0) if isinstance(existing_item, dict) else 0
    )
    try:
        current_quantity = int(current_quantity)
    except (TypeError, ValueError):
        current_quantity = 0
    cart[item_id] = {
        "product_id": product.pk,
        **configuration,
        "quantity": min(current_quantity + configuration["quantity"], 99),
    }
    request.session[CART_SESSION_KEY] = cart
    messages.success(request, f"«{product.name}» добавлен в корзину.")
    return redirect("catalog:cart")


@require_POST
def update_cart_item(request, item_id):
    cart = _session_cart(request)
    item = cart.get(item_id)
    if not isinstance(item, dict):
        messages.error(request, "Товар не найден в корзине.")
        return redirect("catalog:cart")
    form = CartItemForm(request.POST)
    if form.is_valid():
        product_id = int(item.get("product_id"))
        updated_item = {"product_id": product_id, **form.cleaned_data}
        new_item_id = _item_id(product_id, form.cleaned_data)
        if new_item_id != item_id:
            cart.pop(item_id)
            existing_item = cart.get(new_item_id)
            try:
                existing_quantity = int(existing_item.get("quantity", 0))
            except (AttributeError, TypeError, ValueError):
                existing_quantity = 0
            updated_item["quantity"] = min(
                existing_quantity + form.cleaned_data["quantity"], 99
            )
        cart[new_item_id] = updated_item
        request.session[CART_SESSION_KEY] = cart
    else:
        messages.error(request, "Не удалось обновить товар: проверьте выбранные параметры.")
    return redirect("catalog:cart")


@require_POST
def remove_cart_item(request, item_id):
    cart = _session_cart(request)
    cart.pop(item_id, None)
    request.session[CART_SESSION_KEY] = cart
    return redirect("catalog:cart")


@require_POST
def clear_cart(request):
    request.session.pop(CART_SESSION_KEY, None)
    return redirect("catalog:cart")

@cache_public_page
def category_list(request):
    filter_form = CatalogFilterForm(request.GET or None)
    products = Product.objects.filter(
        is_active=True,
        category__is_active=True,
    ).select_related("category")

    if filter_form.is_valid():
        query = filter_form.cleaned_data["query"].strip()
        search_mode = filter_form.cleaned_data["search_mode"]
        selected_categories = filter_form.cleaned_data["categories"]
        min_price = filter_form.cleaned_data["min_price"]
        max_price = filter_form.cleaned_data["max_price"]
        selected_options = {
            "size": filter_form.cleaned_data["sizes"],
            "coating": filter_form.cleaned_data["coatings"],
            "dough": filter_form.cleaned_data["doughs"],
            "color": filter_form.cleaned_data["colors"],
            "occasion": filter_form.cleaned_data["occasions"],
            "packaging": filter_form.cleaned_data["packaging"],
        }

        if query:
            if search_mode == "name":
                if connection.vendor == "sqlite":
                    matching_ids = [
                        product_id
                        for product_id, name, english_name in products.values_list(
                            "pk", "name", "name_en"
                        )
                        if query.casefold()
                        in (english_name if get_language() == "en" and english_name else name).casefold()
                    ]
                    products = products.filter(pk__in=matching_ids)
                else:
                    products = products.filter(
                        Q(name_en__icontains=query)
                        if get_language() == "en"
                        else Q(name__icontains=query)
                    )
            else:
                search_fields = Q(name__icontains=query) | Q(description__icontains=query)
                if get_language() == "en":
                    search_fields |= Q(name_en__icontains=query) | Q(
                        description_en__icontains=query
                    )
                products = products.filter(search_fields)
        if selected_categories:
            products = products.filter(category__in=selected_categories)
        if min_price is not None:
            products = products.filter(price__gte=min_price)
        if max_price is not None:
            products = products.filter(price__lte=max_price)
        for filter_type, values in selected_options.items():
            if values:
                products = products.filter(
                    filter_options__filter_type=filter_type,
                    filter_options__value__in=values,
                    filter_options__is_active=True,
                )
        products = products.distinct()

        sort = filter_form.cleaned_data["sort"] or "popular"
        if sort == "price_asc":
            products = products.order_by(F("price").asc(nulls_last=True), "name")
        elif sort == "price_desc":
            products = products.order_by(F("price").desc(nulls_last=True), "name")
        elif sort == "name":
            products = products.order_by("name")
        else:
            products = products.order_by("-is_featured", "display_order", "name")
    else:
        products = products.order_by("-is_featured", "display_order", "name")

    page_obj, pagination_query = _paginate_products(request, products)
    categories = Category.objects.filter(is_active=True).annotate(
        active_product_count=Count("products", filter=Q(products__is_active=True))
    )
    total_product_count = Product.objects.filter(
        is_active=True,
        category__is_active=True,
    ).count()
    filter_options = ProductFilterOption.objects.filter(is_active=True).annotate(
        product_count=Count(
            "products",
            filter=Q(products__is_active=True, products__category__is_active=True),
        )
    ).distinct()
    selected_filter_values = {
        field: request.GET.getlist(field)
        for field in ("sizes", "coatings", "doughs", "colors", "occasions", "packaging")
    }
    filter_type_labels = dict(ProductFilterOption.FilterType.choices)
    if get_language() == "en":
        filter_type_labels = {
            "size": "Size",
            "coating": "Icing",
            "dough": "Dough",
            "color": "Color",
            "occasion": "Occasion",
            "packaging": "Packaging",
        }
    filter_groups = [
        {
            "type": filter_type,
            "name": field_name,
            "title": filter_type_labels[filter_type],
            "options": filter_options.filter(filter_type=filter_type),
            "selected_values": selected_filter_values[field_name],
        }
        for (filter_type, _label), field_name in zip(
            ProductFilterOption.FilterType.choices,
            ("sizes", "coatings", "doughs", "colors", "occasions", "packaging"),
        )
    ]
    return render(
        request,
        "catalog/category_list.html",
        {
            "categories": categories,
            "quick_categories": categories[:5],
            "products": page_obj.object_list,
            "page_obj": page_obj,
            "pagination_query": pagination_query,
            "total_product_count": total_product_count,
            "filter_groups": filter_groups,
            "favorite_ids": get_favorite_ids(request),
            "filter_form": filter_form,
            "selected_category_ids": request.GET.getlist("categories"),
            "selected_filter_values": selected_filter_values,
        },
    )


@cache_public_page
def category_overview(request):
    categories = Category.objects.filter(is_active=True).annotate(
        active_product_count=Count("products", filter=Q(products__is_active=True))
    )
    return render(
        request,
        "catalog/category_overview.html",
        {"categories": categories},
    )


@require_POST
def toggle_favorite(request, product_id):
    product = get_object_or_404(
        Product,
        pk=product_id,
        is_active=True,
        category__is_active=True,
    )
    favorite_ids = get_favorite_ids(request)
    if product.pk in favorite_ids:
        favorite_ids.remove(product.pk)
        is_favorite = False
    else:
        favorite_ids.add(product.pk)
        is_favorite = True

    request.session["favorite_product_ids"] = sorted(favorite_ids)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return JsonResponse(
            {"is_favorite": is_favorite, "favorites_count": len(favorite_ids)}
        )

    redirect_to = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        redirect_to,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        redirect_to = reverse("catalog:category_list")
    return redirect(redirect_to)


@cache_public_page
def category_detail(request, slug):
    category = get_object_or_404(Category, slug=slug, is_active=True)
    products = category.products.filter(is_active=True)
    page_obj, pagination_query = _paginate_products(request, products)
    return render(
        request,
        "catalog/category_detail.html",
        {
            "category": category,
            "products": page_obj.object_list,
            "page_obj": page_obj,
            "pagination_query": pagination_query,
            "favorite_ids": get_favorite_ids(request),
        },
    )


@cache_public_page
def product_detail(request, category_slug, product_slug):
    category = get_object_or_404(Category, slug=category_slug, is_active=True)
    product = get_object_or_404(
        Product,
        slug=product_slug,
        category=category,
        is_active=True,
    )
    related_products = (
        Product.objects.filter(category=category, is_active=True)
        .exclude(pk=product.pk)
        .order_by("display_order", "name")[:4]
    )
    product_images = (
        [product.display_image_url] if product.display_image_url else []
    )
    product_images.extend(
        image.image.url for image in product.gallery_images.all()
    )
    return render(
        request,
        "catalog/product_detail.html",
        {
            "category": category,
            "product": product,
            "product_images": product_images,
            "related_products": related_products,
            "is_favorite": product.pk in get_favorite_ids(request),
        },
    )
