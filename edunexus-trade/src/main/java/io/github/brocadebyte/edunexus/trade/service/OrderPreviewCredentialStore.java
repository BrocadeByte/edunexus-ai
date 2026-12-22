package io.github.brocadebyte.edunexus.trade.service;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.github.brocadebyte.edunexus.common.exceptions.BizIllegalException;
import io.github.brocadebyte.edunexus.trade.config.TradeProperties;
import io.github.brocadebyte.edunexus.trade.domain.dto.OrderPreviewCredential;
import lombok.RequiredArgsConstructor;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

import java.time.Duration;

import static io.github.brocadebyte.edunexus.trade.constants.TradeErrorInfo.PLACE_ORDER_FAILED;

@Component
@RequiredArgsConstructor
public class OrderPreviewCredentialStore {
    private static final String KEY_PREFIX = "trade:order:preview:";

    private final StringRedisTemplate redisTemplate;
    private final ObjectMapper objectMapper;
    private final TradeProperties tradeProperties;

    public void save(OrderPreviewCredential credential) {
        Duration ttl = Duration.ofMinutes(tradeProperties.getOrderPreviewTTLMinutes());
        redisTemplate.opsForValue().set(key(credential.getOrderId()), serialize(credential), ttl);
    }

    public OrderPreviewCredential get(Long orderId) {
        String value = redisTemplate.opsForValue().get(key(orderId));
        if (value == null) {
            return null;
        }
        try {
            return objectMapper.readValue(value, OrderPreviewCredential.class);
        } catch (JsonProcessingException e) {
            throw new BizIllegalException(0, PLACE_ORDER_FAILED, e);
        }
    }

    public void markOrdered(OrderPreviewCredential credential) {
        credential.setStatus("ORDERED");
        Duration ttl = Duration.ofHours(tradeProperties.getOrderSourceAuditTTLHours());
        redisTemplate.opsForValue().set(key(credential.getOrderId()), serialize(credential), ttl);
    }

    private String serialize(OrderPreviewCredential credential) {
        try {
            return objectMapper.writeValueAsString(credential);
        } catch (JsonProcessingException e) {
            throw new BizIllegalException(0, PLACE_ORDER_FAILED, e);
        }
    }

    private static String key(Long orderId) {
        return KEY_PREFIX + orderId;
    }
}
