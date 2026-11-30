(() => {
    const editor = document.querySelector("[data-product-editor]");
    const template = document.querySelector("#calculator-product-row-template");
    const addButton = document.querySelector("[data-add-product]");
    const countInput = document.querySelector("#id_product_count");
    const countStatus = document.querySelector("[data-product-count]");

    if (!editor || !template || !addButton || !countInput || !countStatus) {
        return;
    }

    const maximumProducts = 30;
    const english = document.documentElement.lang === "en";

    function reindexRows() {
        const rows = [...editor.querySelectorAll("[data-product-row]")];
        rows.forEach((row, index) => {
            row.dataset.productIndex = index;
            const name = row.querySelector("[data-product-name]");
            const heading = row.querySelector("[data-product-heading]");
            const nameEn = row.querySelector("[data-product-name-en]");
            const price = row.querySelector("[data-product-price]");
            const image = row.querySelector("[data-product-image]");
            const originalValue = row.querySelector("[data-product-original-value]");
            const sizes = row.querySelector("[data-product-sizes]");
            const modifiers = row.querySelector("[data-product-modifiers]");
            const leadTimeRules = row.querySelector("[data-product-lead-time-rules]");

            name.name = `product_${index}_name`;
            name.id = `id_product_${index}_name`;
            name.labels[0].htmlFor = name.id;
            nameEn.name = `product_${index}_name_en`;
            nameEn.id = `id_product_${index}_name_en`;
            nameEn.labels[0].htmlFor = nameEn.id;
            price.name = index === 0 ? "base_unit_price" : `product_${index}_base_price`;
            price.id = `id_${price.name}`;
            price.labels[0].htmlFor = price.id;
            image.name = `product_${index}_image`;
            image.id = `id_${image.name}`;
            image.labels[0].htmlFor = image.id;
            originalValue.name = `product_${index}_original_value`;
            originalValue.id = `id_${originalValue.name}`;
            sizes.name = `product_${index}_sizes_json`;
            sizes.id = `id_${sizes.name}`;
            modifiers.name = `product_${index}_modifier_groups_json`;
            modifiers.id = `id_${modifiers.name}`;
            leadTimeRules.name = `product_${index}_lead_time_rules_json`;
            leadTimeRules.id = `id_${leadTimeRules.name}`;

            const removeButton = row.querySelector("[data-remove-product]");
            removeButton.hidden = index === 0;
            const productNumber = english ? `Product ${index + 1}` : `Товар ${index + 1}`;
            heading.textContent = name.value.trim()
                ? `${productNumber} · ${name.value.trim()}`
                : productNumber;
        });

        countInput.value = String(rows.length);
        addButton.disabled = rows.length >= maximumProducts;
        countStatus.textContent = english
            ? `${rows.length} of ${maximumProducts} products`
            : `${rows.length} из ${maximumProducts} товаров`;
    }

    addButton.addEventListener("click", () => {
        const rows = editor.querySelectorAll("[data-product-row]");
        if (rows.length >= maximumProducts) {
            return;
        }

        const index = rows.length;
        const row = template.content.firstElementChild.cloneNode(true);
        row.innerHTML = row.innerHTML.replaceAll("__prefix__", String(index));
        editor.append(row);
        reindexRows();
        row.dispatchEvent(new CustomEvent("calculator-product-added", { bubbles: true }));
        row.querySelector("[data-product-name]").focus();
    });

    editor.addEventListener("click", (event) => {
        const removeButton = event.target.closest("[data-remove-product]");
        if (!removeButton || editor.querySelectorAll("[data-product-row]").length <= 1) {
            return;
        }

        removeButton.closest("[data-product-row]").remove();
        reindexRows();
    });

    editor.addEventListener("input", (event) => {
        if (event.target.matches("[data-product-name]")) {
            reindexRows();
        }
    });

    reindexRows();
})();

(() => {
    const english = document.documentElement.lang === "en";
    const labels = english
        ? {
            sizeLabel: "Size label", price: "Base price (RUB)",
            group: "Group value", groupLabel: "Group name (Russian)",
            groupLabelEn: "Group name (English)", selectGroup: "Select group type",
            flavors: "Flavor", shapes: "Shape", coatings: "Coating",
            packaging: "Packaging", customGroup: "Custom group",
            customGroupValue: "Custom group value",
            deliveryLabel: "Name (Russian)",
            deliveryLabelEn: "Name (English)", deliveryCost: "Delivery cost (RUB)",
            tierThreshold: "Minimum quantity", tierPercent: "Discount (%)",
            optionLabel: "Option name (Russian)", optionLabelEn: "Option name (English)",
            amount: "Price addition", amountType: "Price type", fixed: "RUB",
            percent: "%", addOption: "Add option", remove: "Delete",
            leadTimeCoating: "Coating", selectCoating: "Select coating",
            minQuantity: "Minimum quantity", leadTimeDays: "Production time (days)",
            paymentLabel: "Name (Russian)",
            paymentLabelEn: "Name (English)", discountValue: "Rule value",
            trigger: "Trigger", quantity: "Minimum quantity", payment: "Payment method",
            triggerValue: "Trigger value", percentDiscount: "Percent (%)",
        }
        : {
            sizeLabel: "Название размера", price: "Базовая цена (₽)",
            group: "Значение группы", groupLabel: "Название группы (русский)",
            groupLabelEn: "Название группы (английский)", selectGroup: "Выберите тип группы",
            flavors: "Вкус", shapes: "Форма", coatings: "Покрытие",
            packaging: "Упаковка", customGroup: "Своя группа",
            customGroupValue: "Своё значение группы",
            deliveryLabel: "Название (русский)",
            deliveryLabelEn: "Название (английский)", deliveryCost: "Стоимость доставки (₽)",
            tierThreshold: "Минимальное количество", tierPercent: "Скидка (%)",
            optionLabel: "Название опции (русский)", optionLabelEn: "Название опции (английский)",
            amount: "Доплата", amountType: "Тип цены", fixed: "₽",
            percent: "%", addOption: "Добавить опцию", remove: "Удалить",
            leadTimeCoating: "Покрытие", selectCoating: "Выберите покрытие",
            minQuantity: "Минимальное количество", leadTimeDays: "Срок изготовления (дней)",
            paymentLabel: "Название (русский)",
            paymentLabelEn: "Название (английский)", discountValue: "Значение правила",
            trigger: "Условие", quantity: "Минимальное количество", payment: "Способ оплаты",
            triggerValue: "Значение условия", percentDiscount: "Скидка (%)",
        };

    function field(container, label, value, type = "text", onChange = null, minimum = 0) {
        const wrapper = document.createElement("div");
        wrapper.className = "site-content-form-field";
        const labelElement = document.createElement("label");
        labelElement.textContent = label;
        const input = document.createElement("input");
        input.className = "site-content-form-control";
        input.type = type;
        input.value = value ?? "";
        if (type === "number") {
            input.min = String(minimum);
            input.step = "0.01";
        }
        labelElement.htmlFor = `calculator-config-${Math.random().toString(36).slice(2)}`;
        input.id = labelElement.htmlFor;
        if (onChange) {
            input.addEventListener("input", onChange);
        }
        wrapper.append(labelElement, input);
        container.append(wrapper);
        return input;
    }

    function modifierGroupValueField(container, group, onChange) {
        const standardGroups = ["flavors", "shapes", "coatings", "packaging"];
        const customValue = "__other__";
        const wrapper = document.createElement("div");
        wrapper.className = "site-content-form-field";
        const label = document.createElement("label");
        const select = document.createElement("select");
        select.className = "site-content-form-control";
        label.textContent = labels.group;
        label.htmlFor = `calculator-group-${Math.random().toString(36).slice(2)}`;
        select.id = label.htmlFor;

        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = labels.selectGroup;
        select.append(placeholder);
        standardGroups.forEach((value) => {
            const option = document.createElement("option");
            option.value = value;
            option.textContent = labels[value];
            select.append(option);
        });
        const customOption = document.createElement("option");
        customOption.value = customValue;
        customOption.textContent = labels.customGroup;
        select.append(customOption);

        const customWrapper = document.createElement("div");
        customWrapper.className = "site-content-form-field";
        const customLabel = document.createElement("label");
        const customInput = document.createElement("input");
        customInput.className = "site-content-form-control";
        customInput.type = "text";
        customInput.maxLength = 32;
        customLabel.textContent = labels.customGroupValue;
        customLabel.htmlFor = `calculator-custom-group-${Math.random().toString(36).slice(2)}`;
        customInput.id = customLabel.htmlFor;
        customInput.value = standardGroups.includes(group.value) ? "" : group.value;
        customWrapper.append(customLabel, customInput);

        const isStandard = standardGroups.includes(group.value);
        select.value = isStandard ? group.value : group.value ? customValue : "";
        customWrapper.hidden = select.value !== customValue;
        select.addEventListener("change", () => {
            customWrapper.hidden = select.value !== customValue;
            group.value = select.value === customValue ? customInput.value : select.value;
            onChange();
            if (select.value === customValue) {
                customInput.focus();
            }
        });
        customInput.addEventListener("input", () => {
            group.value = customInput.value;
            onChange();
        });
        wrapper.append(label, select);
        container.append(wrapper, customWrapper);
    }

    function removeButton(container, onRemove) {
        const button = document.createElement("button");
        button.className = "admin-dashboard-site-link";
        button.type = "button";
        button.textContent = labels.remove;
        button.addEventListener("click", onRemove);
        container.append(button);
        return button;
    }

    function initializeProductPricing(editor) {
        if (editor.dataset.initialized) {
            return;
        }
        editor.dataset.initialized = "true";
        const row = editor.closest("[data-product-row]");
        const sizesInput = row.querySelector("[data-product-sizes]");
        const groupsInput = row.querySelector("[data-product-modifiers]");
        const leadTimeInput = row.querySelector("[data-product-lead-time-rules]");
        const sizesList = editor.querySelector("[data-sizes-list]");
        const groupsList = editor.querySelector("[data-modifier-groups-list]");
        const leadTimeRulesList = editor.querySelector("[data-lead-time-rules-list]");
        const read = (input) => {
            try {
                const value = JSON.parse(input.value || "[]");
                return Array.isArray(value) ? value : [];
            } catch {
                return [];
            }
        };
        let sizes = read(sizesInput);
        let groups = read(groupsInput);
        let leadTimeRules = read(leadTimeInput);
        const generatedSizeValues = new WeakSet();
        const generatedOptionValues = new WeakSet();
        const save = () => {
            sizesInput.value = JSON.stringify(sizes);
            groupsInput.value = JSON.stringify(groups);
            leadTimeInput.value = JSON.stringify(leadTimeRules);
        };

        function sizeValueFromLabel(size) {
            const base = size.label
                .trim()
                .toLocaleLowerCase()
                .normalize("NFKC")
                .replace(/[^\p{L}\p{N}]+/gu, "-")
                .replace(/^-+|-+$/g, "") || "size";
            const existingValues = new Set(
                sizes
                    .filter((candidate) => candidate !== size)
                    .map((candidate) => candidate.value),
            );
            let value = base;
            let suffix = 2;
            while (existingValues.has(value)) {
                value = `${base}-${suffix}`;
                suffix += 1;
            }
            return value;
        }

        function optionValueFromLabel(option, group) {
            const base = (option.label || option.label_en || "")
                .trim()
                .toLocaleLowerCase()
                .normalize("NFKC")
                .replace(/[^\p{L}\p{N}]+/gu, "-")
                .replace(/^-+|-+$/g, "")
                .slice(0, 32);
            if (!base) {
                return "";
            }
            const existingValues = new Set(
                (group.options || [])
                    .filter((candidate) => candidate !== option)
                    .map((candidate) => candidate.value),
            );
            let value = base;
            let suffix = 2;
            while (existingValues.has(value)) {
                const ending = `-${suffix}`;
                value = `${base.slice(0, 32 - ending.length)}${ending}`;
                suffix += 1;
            }
            return value;
        }

        function renderSizes() {
            sizesList.replaceChildren();
            sizes.forEach((size, index) => {
                const card = document.createElement("article");
                card.className = "calculator-option-image-card";
                const changed = () => save();
                field(card, labels.sizeLabel, size.label, "text", (event) => {
                    size.label = event.target.value;
                    if (generatedSizeValues.has(size)) {
                        size.value = sizeValueFromLabel(size);
                    }
                    changed();
                });
                field(card, labels.price, size.base_price, "number", (event) => {
                    size.base_price = event.target.value;
                    changed();
                });
                removeButton(card, () => {
                    sizes.splice(index, 1);
                    renderSizes();
                    save();
                });
                sizesList.append(card);
            });
        }

        function renderGroups() {
            groupsList.replaceChildren();
            groups.forEach((group, groupIndex) => {
                const card = document.createElement("article");
                card.className = "calculator-option-image-card";
                const changed = () => save();
                modifierGroupValueField(card, group, () => {
                    changed();
                    renderLeadTimeRules();
                });
                field(card, labels.groupLabel, group.label, "text", (event) => {
                    group.label = event.target.value;
                    changed();
                    renderLeadTimeRules();
                });
                field(card, labels.groupLabelEn, group.label_en, "text", (event) => {
                    group.label_en = event.target.value;
                    changed();
                    renderLeadTimeRules();
                });
                const optionsList = document.createElement("div");
                optionsList.className = "calculator-option-image-grid";
                (group.options || []).forEach((option, optionIndex) => {
                    const optionCard = document.createElement("div");
                    optionCard.className = "calculator-option-image-card";
                    field(optionCard, labels.optionLabel, option.label, "text", (event) => {
                        option.label = event.target.value;
                        if (generatedOptionValues.has(option)) {
                            option.value = optionValueFromLabel(option, group);
                        }
                        changed();
                        renderLeadTimeRules();
                    });
                    field(optionCard, labels.optionLabelEn, option.label_en, "text", (event) => {
                        option.label_en = event.target.value;
                        if (generatedOptionValues.has(option)) {
                            option.value = optionValueFromLabel(option, group);
                        }
                        changed();
                        renderLeadTimeRules();
                    });
                    field(
                        optionCard,
                        labels.amount,
                        option.amount,
                        "number",
                        (event) => {
                            option.amount = event.target.value;
                            changed();
                        },
                        -1000000000,
                    );
                    const typeWrapper = document.createElement("div");
                    typeWrapper.className = "site-content-form-field";
                    const typeLabel = document.createElement("label");
                    typeLabel.textContent = labels.amountType;
                    const typeSelect = document.createElement("select");
                    typeSelect.className = "site-content-form-control";
                    [[labels.fixed, "fixed"], [labels.percent, "percent"]].forEach(([text, value]) => {
                        const optionElement = document.createElement("option");
                        optionElement.value = value;
                        optionElement.textContent = text;
                        typeSelect.append(optionElement);
                    });
                    typeSelect.value = option.amount_type || "fixed";
                    typeSelect.addEventListener("change", () => {
                        option.amount_type = typeSelect.value;
                        changed();
                    });
                    typeWrapper.append(typeLabel, typeSelect);
                    optionCard.append(typeWrapper);
                    removeButton(optionCard, () => {
                        group.options.splice(optionIndex, 1);
                        renderGroups();
                        save();
                    });
                    optionsList.append(optionCard);
                });
                const addOption = document.createElement("button");
                addOption.className = "admin-dashboard-site-link";
                addOption.type = "button";
                addOption.textContent = labels.addOption;
                addOption.addEventListener("click", () => {
                    group.options = group.options || [];
                    const option = {
                        value: "", label: "", label_en: "", amount: "0", amount_type: "fixed",
                    };
                    generatedOptionValues.add(option);
                    group.options.push(option);
                    renderGroups();
                    renderLeadTimeRules();
                    save();
                });
                card.append(optionsList, addOption);
                removeButton(card, () => {
                    groups.splice(groupIndex, 1);
                    renderGroups();
                    renderLeadTimeRules();
                    save();
                });
                groupsList.append(card);
            });
        }

        function renderLeadTimeRules() {
            if (!leadTimeRulesList) {
                return;
            }
            leadTimeRulesList.replaceChildren();
            const coatingGroup = groups.find((group) => (
                ["coating", "coatings"].includes(String(group.value || "").trim().toLowerCase())
                || String(group.label || "").trim().toLowerCase() === "покрытие"
                || String(group.label_en || "").trim().toLowerCase() === "coating"
            ));
            const coatingOptions = (coatingGroup?.options || []).map((option) => ({
                value: option.value,
                label: english
                    ? (option.label_en || option.label)
                    : (option.label || option.label_en),
            }));
            leadTimeRules.forEach((rule, index) => {
                const card = document.createElement("article");
                card.className = "calculator-option-image-card";
                const coatingWrapper = document.createElement("div");
                coatingWrapper.className = "site-content-form-field";
                const coatingLabel = document.createElement("label");
                coatingLabel.textContent = labels.leadTimeCoating;
                const coatingSelect = document.createElement("select");
                coatingSelect.className = "site-content-form-control";
                const placeholder = document.createElement("option");
                placeholder.value = "";
                placeholder.textContent = labels.selectCoating;
                coatingSelect.append(placeholder);
                coatingOptions.forEach((coating) => {
                    const option = document.createElement("option");
                    option.value = coating.value;
                    option.textContent = coating.label;
                    coatingSelect.append(option);
                });
                if (
                    rule.coating_value
                    && !coatingOptions.some((option) => option.value === rule.coating_value)
                ) {
                    const missingOption = document.createElement("option");
                    missingOption.value = rule.coating_value;
                    missingOption.textContent = `${rule.coating_value} (missing)`;
                    coatingSelect.append(missingOption);
                }
                coatingSelect.value = rule.coating_value || "";
                coatingLabel.htmlFor = `calculator-lead-coating-${row.dataset.productIndex}-${index}`;
                coatingSelect.id = coatingLabel.htmlFor;
                coatingSelect.addEventListener("change", () => {
                    rule.coating_value = coatingSelect.value;
                    save();
                });
                coatingWrapper.append(coatingLabel, coatingSelect);
                const minQuantity = field(card, labels.minQuantity, rule.min_quantity, "number", (event) => {
                    rule.min_quantity = event.target.value;
                    save();
                }, 1);
                minQuantity.step = "1";
                minQuantity.max = "10000";
                const days = field(card, labels.leadTimeDays, rule.days, "number", (event) => {
                    rule.days = event.target.value;
                    save();
                }, 1);
                days.step = "1";
                days.max = "365";
                card.prepend(coatingWrapper);
                removeButton(card, () => {
                    leadTimeRules.splice(index, 1);
                    renderLeadTimeRules();
                    save();
                });
                leadTimeRulesList.append(card);
            });
        }

        editor.querySelector("[data-add-size]").addEventListener("click", () => {
            const size = { value: "", label: "", base_price: "0" };
            generatedSizeValues.add(size);
            sizes.push(size);
            renderSizes();
            save();
        });
        editor.querySelector("[data-add-modifier-group]").addEventListener("click", () => {
            const option = {
                value: "", label: "", label_en: "", amount: "0", amount_type: "fixed",
            };
            const group = {
                value: "", label: "", label_en: "",
                options: [option],
            };
            generatedOptionValues.add(option);
            groups.push(group);
            renderGroups();
            renderLeadTimeRules();
            save();
        });
        editor.querySelector("[data-add-lead-time-rule]").addEventListener("click", () => {
            if (leadTimeRules.length >= 100) {
                return;
            }
            leadTimeRules.push({ coating_value: "", min_quantity: "1", days: "1" });
            renderLeadTimeRules();
            save();
        });
        renderSizes();
        renderGroups();
        renderLeadTimeRules();
    }

    document.querySelectorAll("[data-product-pricing]").forEach(initializeProductPricing);
    document.addEventListener("calculator-product-added", (event) => {
        const editor = event.target.querySelector("[data-product-pricing]");
        if (editor) {
            initializeProductPricing(editor);
        }
    });

    document.querySelectorAll("[data-configuration-editor]").forEach((editor) => {
        const key = editor.dataset.configurationEditor;
        const hidden = editor.querySelector('input[type="hidden"]');
        const list = editor.querySelector("[data-configuration-items]");
        let entries = [];
        try {
            entries = JSON.parse(hidden.value || "[]");
        } catch {
            entries = [];
        }
        const sync = () => { hidden.value = JSON.stringify(entries); };
        const isPayment = key === "payment_methods";
        const isDelivery = key === "delivery_options";
        const isDiscountTier = key === "discount_tiers";
        const maximumEntries = isDelivery || isDiscountTier ? 30 : null;
        let nextPaymentValue = 1;
        let nextDeliveryValue = 1;
        if (isPayment) {
            entries.forEach((entry) => {
                const match = /^payment-(\d+)$/.exec(entry.value || "");
                if (match) {
                    nextPaymentValue = Math.max(nextPaymentValue, Number(match[1]) + 1);
                }
            });
        }
        if (isDelivery) {
            entries.forEach((entry) => {
                const match = /^delivery-(\d+)$/.exec(entry.value || "");
                if (match) {
                    nextDeliveryValue = Math.max(nextDeliveryValue, Number(match[1]) + 1);
                }
            });
        }
        function createPaymentValue() {
            let value;
            do {
                value = `payment-${nextPaymentValue++}`;
            } while (entries.some((entry) => entry.value === value));
            return value;
        }
        function createDeliveryValue() {
            let value;
            do {
                value = `delivery-${nextDeliveryValue++}`;
            } while (entries.some((entry) => entry.value === value));
            return value;
        }
        function renderEntries() {
            list.replaceChildren();
            entries.forEach((entry, index) => {
            const card = document.createElement("article");
            card.className = "calculator-option-image-card";
            const onInput = () => sync();
            if (isDelivery) {
                field(card, labels.deliveryLabel, entry.label, "text", (event) => { entry.label = event.target.value; onInput(); });
                field(card, labels.deliveryLabelEn, entry.label_en, "text", (event) => { entry.label_en = event.target.value; onInput(); });
                field(card, labels.deliveryCost, entry.cost, "number", (event) => { entry.cost = event.target.value; onInput(); });
            } else if (isDiscountTier) {
                const threshold = field(card, labels.tierThreshold, entry.threshold, "number", (event) => { entry.threshold = event.target.value; onInput(); }, 1);
                threshold.step = "1";
                const percent = field(card, labels.tierPercent, entry.percent, "number", (event) => { entry.percent = event.target.value; onInput(); });
                percent.step = "1";
                percent.max = "100";
            } else if (isPayment) {
                field(card, labels.paymentLabel, entry.label, "text", (event) => { entry.label = event.target.value; onInput(); });
                field(card, labels.paymentLabelEn, entry.label_en, "text", (event) => { entry.label_en = event.target.value; onInput(); });
            } else {
                field(card, labels.discountValue, entry.value, "text", (event) => { entry.value = event.target.value; onInput(); });
                field(card, labels.paymentLabel, entry.label, "text", (event) => { entry.label = event.target.value; onInput(); });
                field(card, labels.paymentLabelEn, entry.label_en, "text", (event) => { entry.label_en = event.target.value; onInput(); });
                const triggerWrapper = document.createElement("div");
                triggerWrapper.className = "site-content-form-field";
                const triggerLabel = document.createElement("label");
                triggerLabel.textContent = labels.trigger;
                const triggerSelect = document.createElement("select");
                triggerSelect.className = "site-content-form-control";
                [[labels.quantity, "quantity"], [labels.payment, "payment"]].forEach(([text, value]) => {
                    const option = document.createElement("option");
                    option.value = value;
                    option.textContent = text;
                    triggerSelect.append(option);
                });
                triggerSelect.value = entry.trigger || "quantity";
                triggerSelect.addEventListener("change", () => { entry.trigger = triggerSelect.value; onInput(); });
                triggerWrapper.append(triggerLabel, triggerSelect);
                card.append(triggerWrapper);
                field(card, entry.trigger === "payment" ? labels.payment : labels.quantity, entry.trigger_value, "text", (event) => { entry.trigger_value = event.target.value; onInput(); });
                field(card, labels.amount, entry.amount, "number", (event) => { entry.amount = event.target.value; onInput(); });
                const amountType = document.createElement("select");
                amountType.className = "site-content-form-control";
                [["RUB", "fixed"], [labels.percentDiscount, "percent"]].forEach(([text, value]) => {
                    const option = document.createElement("option");
                    option.value = value;
                    option.textContent = text;
                    amountType.append(option);
                });
                amountType.value = entry.amount_type || "percent";
                amountType.addEventListener("change", () => { entry.amount_type = amountType.value; onInput(); });
                card.append(amountType);
            }
            const deleteButton = removeButton(card, () => {
                if (isDelivery && entries.length <= 1) {
                    return;
                }
                entries.splice(index, 1);
                renderEntries();
                sync();
                addButton.disabled = maximumEntries !== null && entries.length >= maximumEntries;
            });
            deleteButton.hidden = isDelivery && entries.length <= 1;
            list.append(card);
            });
        }
        renderEntries();
        const addButton = editor.querySelector("[data-add-configuration-item]");
        addButton.disabled = maximumEntries !== null && entries.length >= maximumEntries;
        addButton.addEventListener("click", () => {
            if (maximumEntries !== null && entries.length >= maximumEntries) {
                return;
            }
            if (isDelivery) {
                entries.push({ value: createDeliveryValue(), label: "", label_en: "", cost: "0" });
            } else if (isDiscountTier) {
                entries.push({ threshold: "", percent: "0" });
            } else if (isPayment) {
                entries.push({ value: createPaymentValue(), label: "", label_en: "" });
            } else {
                entries.push({ value: "", label: "", label_en: "", trigger: "quantity", trigger_value: "", amount_type: "percent", amount: "0" });
            }
            renderEntries();
            sync();
            addButton.disabled = maximumEntries !== null && entries.length >= maximumEntries;
        });
        sync();
    });
})();

(() => {
    const template = document.querySelector("#calculator-option-row-template");
    const maximumOptions = 30;

    document.querySelectorAll("[data-option-editor]").forEach((editor) => {
        const group = editor.dataset.optionGroup;
        const section = editor.closest(".calculator-option-image-section");
        const countInput = section.querySelector("[data-option-count]");
        const addButton = section.querySelector("[data-add-option]");

        if (!group || !countInput || !addButton || !template) {
            return;
        }

        function reindexRows() {
            const rows = [...editor.querySelectorAll("[data-option-row]")];
            rows.forEach((row, index) => {
                row.querySelectorAll("[data-option-input]").forEach((input) => {
                    const kind = input.dataset.optionInput;
                    const name = kind === "image"
                        ? `option_image_${group}_${index}`
                        : `option_${group}_${index}_${kind.replace("-", "_")}`;
                    input.name = name;
                    input.id = `id_${name}`;
                    const field = input.closest(".site-content-form-field");
                    const label = field ? field.querySelector("label") : null;
                    if (label) {
                        label.htmlFor = input.id;
                    }
                    if (kind === "image" && field) {
                        const clearInput = field.querySelector(
                            'input[type="checkbox"][name$="-clear"]'
                        );
                        if (clearInput) {
                            clearInput.name = `${name}-clear`;
                            clearInput.id = `${input.id}-clear_id`;
                            field.querySelectorAll("label").forEach((clearLabel) => {
                                if (clearLabel.htmlFor.endsWith("_clear_id")) {
                                    clearLabel.htmlFor = clearInput.id;
                                }
                            });
                        }
                    }
                });

                const removeButton = row.querySelector("[data-remove-option]");
                if (!removeButton.dataset.removeBound) {
                    removeButton.dataset.removeBound = "true";
                    removeButton.addEventListener("click", () => {
                        if (editor.querySelectorAll("[data-option-row]").length <= 1) {
                            return;
                        }

                        removeButton.closest("[data-option-row]").remove();
                        reindexRows();
                    });
                }
                removeButton.hidden = rows.length <= 1;
            });

            countInput.value = String(rows.length);
            addButton.disabled = rows.length >= maximumOptions;
        }

        addButton.addEventListener("click", () => {
            const rows = editor.querySelectorAll("[data-option-row]");
            if (rows.length >= maximumOptions) {
                return;
            }

            const row = template.content.firstElementChild.cloneNode(true);
            row.innerHTML = row.innerHTML
                .replaceAll("__group__", group)
                .replaceAll("__prefix__", String(rows.length));
            if (group === "shapes") {
                const extraField = row.querySelector("[data-option-extra-field]");
                if (extraField) {
                    extraField.remove();
                }
            }
            editor.append(row);
            reindexRows();
            row.querySelector('[data-option-input="label"]').focus();
        });

        reindexRows();
    });
})();
