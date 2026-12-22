package io.github.brocadebyte.edunexus.trade.service.impl;

import io.github.brocadebyte.edunexus.api.client.course.CourseClient;
import io.github.brocadebyte.edunexus.api.client.promotion.PromotionClient;
import io.github.brocadebyte.edunexus.api.constants.CourseStatus;
import io.github.brocadebyte.edunexus.api.dto.course.CourseSimpleInfoDTO;
import io.github.brocadebyte.edunexus.api.dto.promotion.CouponDiscountDTO;
import io.github.brocadebyte.edunexus.common.autoconfigure.mq.RabbitMqHelper;
import io.github.brocadebyte.edunexus.common.exceptions.BadRequestException;
import io.github.brocadebyte.edunexus.common.exceptions.BizIllegalException;
import io.github.brocadebyte.edunexus.common.utils.UserContext;
import io.github.brocadebyte.edunexus.trade.config.TradeProperties;
import io.github.brocadebyte.edunexus.trade.constants.OrderStatus;
import io.github.brocadebyte.edunexus.trade.domain.dto.OrderPreviewCredential;
import io.github.brocadebyte.edunexus.trade.domain.dto.PlaceOrderDTO;
import io.github.brocadebyte.edunexus.trade.domain.po.Order;
import io.github.brocadebyte.edunexus.trade.domain.po.OrderDetail;
import io.github.brocadebyte.edunexus.trade.domain.vo.PlaceOrderResultVO;
import io.github.brocadebyte.edunexus.trade.service.ICartService;
import io.github.brocadebyte.edunexus.trade.service.IOrderDetailService;
import io.github.brocadebyte.edunexus.trade.service.OrderPlacementTransactionExecutor;
import io.github.brocadebyte.edunexus.trade.service.OrderPreviewCredentialStore;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.redisson.api.RLock;
import org.redisson.api.RedissonClient;

import java.time.LocalDateTime;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class OrderServiceImplSecurityTest {

    private CourseClient courseClient;
    private PromotionClient promotionClient;
    private IOrderDetailService detailService;
    private ICartService cartService;
    private OrderPreviewCredentialStore credentialStore;
    private RLock lock;
    private OrderServiceImpl service;

    @BeforeEach
    void setUp() throws InterruptedException {
        courseClient = mock(CourseClient.class);
        promotionClient = mock(PromotionClient.class);
        detailService = mock(IOrderDetailService.class);
        cartService = mock(ICartService.class);
        credentialStore = mock(OrderPreviewCredentialStore.class);
        RedissonClient redissonClient = mock(RedissonClient.class);
        lock = mock(RLock.class);
        when(redissonClient.getLock(anyString())).thenReturn(lock);
        when(lock.tryLock(5, TimeUnit.SECONDS)).thenReturn(true);
        when(lock.isHeldByCurrentThread()).thenReturn(true);

        OrderPlacementTransactionExecutor transactionExecutor = mock(OrderPlacementTransactionExecutor.class);
        when(transactionExecutor.execute(any())).thenAnswer(invocation ->
                invocation.<java.util.function.Supplier<?>>getArgument(0).get());

        TradeProperties properties = new TradeProperties();
        properties.setOrderPreviewTTLMinutes(15);
        service = spy(new OrderServiceImpl(
                courseClient,
                detailService,
                cartService,
                properties,
                mock(RabbitMqHelper.class),
                promotionClient,
                credentialStore,
                redissonClient,
                transactionExecutor
        ));
        UserContext.setUser(42L);
    }

    @AfterEach
    void tearDown() {
        UserContext.removeUser();
    }

    @Test
    void prePlaceOrderBindsPreviewToCurrentUserAndRecommendedCoupons() {
        CourseSimpleInfoDTO course = course(7L, 10_000);
        CouponDiscountDTO discount = discount(List.of(301L), 2_000, Map.of(7L, 2_000));
        when(courseClient.getSimpleInfoList(List.of(7L))).thenReturn(List.of(course));
        when(promotionClient.findDiscountSolution(anyList())).thenReturn(List.of(discount));

        var result = service.prePlaceOrder(List.of(7L));

        var credential = org.mockito.ArgumentCaptor.forClass(OrderPreviewCredential.class);
        verify(credentialStore).save(credential.capture());
        assertEquals(result.getOrderId(), credential.getValue().getOrderId());
        assertEquals(42L, credential.getValue().getUserId());
        assertEquals(List.of(7L), credential.getValue().getCourseIds());
        assertEquals(List.of(301L), credential.getValue().getRecommendedCouponIds());
        assertEquals("PREVIEW", credential.getValue().getStatus());
        assertEquals("PORTAL", credential.getValue().getSource());
        verify(service, never()).saveOrderAndDetails(any(), anyList());
    }

    @Test
    void placeOrderRejectsCrossUserPreview() {
        long orderId = 99L;
        doReturn(null).when(service).getById(orderId);
        when(credentialStore.get(orderId)).thenReturn(credential(orderId, 43L, List.of(7L)));

        assertThrows(BadRequestException.class, () -> service.placeOrder(form(orderId, List.of(7L), null)));

        verify(courseClient, never()).getSimpleInfoList(anyList());
        verify(service, never()).saveOrderAndDetails(any(), anyList());
    }

    @Test
    void placeOrderRejectsExpiredAndTamperedPreviews() {
        long expiredOrderId = 100L;
        doReturn(null).when(service).getById(expiredOrderId);
        OrderPreviewCredential expired = credential(expiredOrderId, 42L, List.of(7L));
        expired.setExpiresAt(LocalDateTime.now().minusSeconds(1));
        when(credentialStore.get(expiredOrderId)).thenReturn(expired);
        assertThrows(BizIllegalException.class,
                () -> service.placeOrder(form(expiredOrderId, List.of(7L), null)));

        long tamperedOrderId = 101L;
        doReturn(null).when(service).getById(tamperedOrderId);
        when(credentialStore.get(tamperedOrderId))
                .thenReturn(credential(tamperedOrderId, 42L, List.of(7L)));
        assertThrows(BizIllegalException.class,
                () -> service.placeOrder(form(tamperedOrderId, List.of(8L), null)));

        verify(service, never()).saveOrderAndDetails(any(), anyList());
    }

    @Test
    void placeOrderRejectsCouponOutsidePreviewSolutions() {
        long orderId = 102L;
        doReturn(null).when(service).getById(orderId);
        OrderPreviewCredential credential = credential(orderId, 42L, List.of(7L));
        credential.setRecommendedCouponIds(List.of(301L));
        when(credentialStore.get(orderId)).thenReturn(credential);

        assertThrows(BizIllegalException.class,
                () -> service.placeOrder(form(orderId, List.of(7L), List.of(999L))));

        verify(promotionClient, never()).queryDiscountDetailByOrder(any());
    }

    @Test
    void repeatedPlaceOrderReturnsExistingOrderWithoutWritingAgain() {
        long orderId = 103L;
        Order existing = new Order()
                .setId(orderId)
                .setUserId(42L)
                .setStatus(OrderStatus.NO_PAY.getValue())
                .setTotalAmount(10_000)
                .setRealAmount(8_000)
                .setDiscountAmount(2_000)
                .setCouponIds(List.of(301L))
                .setCreateTime(LocalDateTime.now());
        doReturn(existing).when(service).getById(orderId);
        when(detailService.queryCourseIdsByOrderId(orderId)).thenReturn(List.of(7L));

        PlaceOrderResultVO result = service.placeOrder(
                form(orderId, List.of(7L), List.of(301L)));

        assertEquals(orderId, result.getOrderId());
        assertEquals(8_000, result.getPayAmount());
        verify(credentialStore, never()).get(anyLong());
        verify(service, never()).saveOrderAndDetails(any(), anyList());
    }

    @Test
    void finalOrderRechecksCoursePriceAndCouponEligibility() {
        long orderId = 104L;
        doReturn(null).when(service).getById(orderId);
        OrderPreviewCredential credential = credential(orderId, 42L, List.of(7L));
        credential.setRecommendedCouponIds(List.of(301L));
        when(credentialStore.get(orderId)).thenReturn(credential);
        when(courseClient.getSimpleInfoList(List.of(7L)))
                .thenReturn(List.of(course(7L, 12_000)));
        when(promotionClient.queryDiscountDetailByOrder(any()))
                .thenReturn(discount(List.of(301L), 2_500, Map.of(7L, 2_500)));

        AtomicReference<Order> savedOrder = new AtomicReference<>();
        AtomicReference<List<OrderDetail>> savedDetails = new AtomicReference<>();
        doAnswer(invocation -> {
            savedOrder.set(invocation.getArgument(0));
            savedDetails.set(invocation.getArgument(1));
            return null;
        }).when(service).saveOrderAndDetails(any(Order.class), anyList());

        PlaceOrderResultVO result = service.placeOrder(
                form(orderId, List.of(7L), List.of(301L)));

        assertEquals(9_500, result.getPayAmount());
        assertEquals(12_000, savedOrder.get().getTotalAmount());
        assertEquals(2_500, savedOrder.get().getDiscountAmount());
        assertEquals(9_500, savedDetails.get().get(0).getRealPayAmount());
        verify(promotionClient).writeOffCoupon(List.of(301L));
        verify(credentialStore).markOrdered(credential);
    }

    @Test
    void queryOrderRejectsAnotherUsersOrder() {
        Order order = new Order().setId(105L).setUserId(43L);
        doReturn(order).when(service).getById(105L);

        assertThrows(BadRequestException.class, () -> service.queryOrderById(105L));
        assertThrows(BizIllegalException.class, () -> service.queryOrderStatus(105L));
        verify(detailService, never()).queryByOrderId(anyLong());
    }

    private static PlaceOrderDTO form(Long orderId, List<Long> courseIds, List<Long> couponIds) {
        return PlaceOrderDTO.builder()
                .orderId(orderId)
                .courseIds(courseIds)
                .couponIds(couponIds)
                .build();
    }

    private static OrderPreviewCredential credential(Long orderId, Long userId, List<Long> courseIds) {
        return OrderPreviewCredential.builder()
                .orderId(orderId)
                .userId(userId)
                .courseIds(courseIds)
                .recommendedCouponIds(List.of())
                .createdAt(LocalDateTime.now())
                .expiresAt(LocalDateTime.now().plusMinutes(15))
                .status("PREVIEW")
                .source("AI_ASSISTANT")
                .build();
    }

    private static CourseSimpleInfoDTO course(Long id, Integer price) {
        CourseSimpleInfoDTO course = new CourseSimpleInfoDTO();
        course.setId(id);
        course.setName("Java 安全购买");
        course.setPrice(price);
        course.setStatus(CourseStatus.SHELF.getValue());
        course.setPurchaseEndTime(LocalDateTime.now().plusDays(30));
        course.setThirdCateId(3L);
        course.setValidDuration(12);
        return course;
    }

    private static CouponDiscountDTO discount(
            List<Long> ids, Integer amount, Map<Long, Integer> detail) {
        return new CouponDiscountDTO()
                .setIds(ids)
                .setDiscountAmount(amount)
                .setDiscountDetail(detail);
    }
}
