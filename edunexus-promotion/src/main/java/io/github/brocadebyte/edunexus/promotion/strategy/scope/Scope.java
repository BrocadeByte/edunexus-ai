package io.github.brocadebyte.edunexus.promotion.strategy.scope;

import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCourseDTO;
import io.github.brocadebyte.edunexus.promotion.constants.ScopeType;

import java.util.List;

public interface Scope {

    boolean canUse(OrderCourseDTO course);

    ScopeType getType();

    List<Long> getScopeIds();
}
