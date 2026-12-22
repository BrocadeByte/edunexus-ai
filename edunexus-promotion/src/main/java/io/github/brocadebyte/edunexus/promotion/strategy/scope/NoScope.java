package io.github.brocadebyte.edunexus.promotion.strategy.scope;

import io.github.brocadebyte.edunexus.api.dto.promotion.OrderCourseDTO;
import io.github.brocadebyte.edunexus.promotion.constants.ScopeType;

import java.util.List;

public class NoScope implements Scope{

    @Override
    public boolean canUse(OrderCourseDTO course) {
        return true;
    }

    @Override
    public ScopeType getType() {
        return ScopeType.ALL;
    }

    @Override
    public List<Long> getScopeIds() {
        return null;
    }

}
