package com.nexaflow.worker.labs;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.function.Supplier;

/** The lab modules this image can run, selected with LAB_MODULE. */
public final class Labs {
    private static final Map<String, Supplier<Lab>> MODULES = new LinkedHashMap<>();

    static {
        MODULES.put("DocumentExport", DocumentExport::new);
        MODULES.put("ContractLayout", ContractLayout::new);
        MODULES.put("ApprovalCondition", ApprovalCondition::new);
        MODULES.put("LegacyStatement", LegacyStatement::new);
        MODULES.put("InternalRules", InternalRules::new);
        MODULES.put("SoapStatement", SoapStatement::new);
        MODULES.put("SoapClause", SoapClause::new);
        MODULES.put("GqlDocument", GqlDocument::new);
        MODULES.put("GqlRouting", GqlRouting::new);
        MODULES.put("VhRoutingRules", VhRoutingRules::new);
        MODULES.put("InsCountersigned", InsCountersigned::new);
        MODULES.put("InsApprovalBridge", InsApprovalBridge::new);
        MODULES.put("VhLayoutSyntax", VhLayoutSyntax::new);
        MODULES.put("InsDelegatedRouting", InsDelegatedRouting::new);
    }

    private Labs() {}

    public static Lab create(String module) {
        Supplier<Lab> factory = MODULES.get(module);
        if (factory == null) {
            throw new IllegalArgumentException("Unknown LAB_MODULE: " + module);
        }
        return factory.get();
    }
}
