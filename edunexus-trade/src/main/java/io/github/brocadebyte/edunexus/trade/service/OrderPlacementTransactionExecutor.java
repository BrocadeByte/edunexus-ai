package io.github.brocadebyte.edunexus.trade.service;

import org.springframework.stereotype.Component;
import org.springframework.transaction.annotation.Transactional;

import java.util.function.Supplier;

@Component
public class OrderPlacementTransactionExecutor {

    @Transactional(rollbackFor = Exception.class)
    public <T> T execute(Supplier<T> action) {
        return action.get();
    }
}
